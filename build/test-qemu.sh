#!/bin/bash
# Boot the ISO headless in QEMU and take screenshots via the QEMU monitor.
# usage: test-qemu.sh path.iso outdir "t1 t2 t3"   (seconds at which to screenshot)
ISO="$1"; OUT="${2:-.}"; TIMES="${3:-90}"
mkdir -p "$OUT"; SOCK="$OUT/mon.sock"; rm -f "$SOCK" "$OUT"/shot_*
qemu-system-x86_64 -m 2048 -smp 2 -cdrom "$ISO" -boot d -vga std -display none \
  -monitor unix:"$SOCK",server,nowait -serial file:"$OUT/serial.log" -net nic -net user -audiodev wav,id=a0,path="$OUT/audio.wav" -device intel-hda -device hda-duplex,audiodev=a0 &
QP=$!
prev=0
for t in $TIMES; do
  sleep $((t - prev)); prev=$t
  echo "screendump $OUT/shot_$t.ppm" | socat - UNIX-CONNECT:"$SOCK" >/dev/null
done
sleep 1; echo quit | socat - UNIX-CONNECT:"$SOCK" >/dev/null 2>&1; wait $QP 2>/dev/null
for f in "$OUT"/shot_*.ppm; do convert "$f" "${f%.ppm}.png"; done
