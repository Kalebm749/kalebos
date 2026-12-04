#!/bin/bash
# Boot an ISO headless in QEMU with `kalebos.selftest` and decide pass/fail from the serial console.
# usage: smoke-test.sh path.iso [outdir] [timeout-seconds]
# Pass needs both: KALEBOS-SELFTEST: PASS (the system's own checks) and KALEBOS-GUI-READY (the graphical shell started).
set -u
ISO="$1"; OUT="${2:-smoke}"; LIMIT="${3:-900}"
mkdir -p "$OUT"; rm -f "$OUT"/serial.log "$OUT"/shot*
ACCEL=tcg; [ -w /dev/kvm ] && ACCEL=kvm
# The boot menu's command line cannot be edited headless, so boot the ISO's own kernel and initrd directly with the self-test flag.
WORKDIR="$(mktemp -d)"
xorriso -osirrox on -indev "$ISO" -extract /live/vmlinuz "$WORKDIR/vmlinuz" -extract /live/initrd.img "$WORKDIR/initrd.img" >/dev/null 2>&1
qemu-system-x86_64 -accel "$ACCEL" -m 2048 -smp 2 -cdrom "$ISO" -vga std -display none \
  -kernel "$WORKDIR/vmlinuz" -initrd "$WORKDIR/initrd.img" \
  -append "boot=live components quiet username=kaleb hostname=kalebos kalebos.selftest console=ttyS0" \
  -serial file:"$OUT/serial.log" -monitor unix:"$OUT/mon.sock",server,nowait -net nic -net user -no-reboot &
QP=$!
trap 'kill $QP 2>/dev/null' EXIT
SECS=0; RESULT=timeout
while [ $SECS -lt "$LIMIT" ]; do
  sleep 5; SECS=$((SECS + 5))
  if grep -aq "KALEBOS-SELFTEST: FAIL\|KALEBOS-GUI-TIMEOUT" "$OUT/serial.log" 2>/dev/null; then RESULT=fail; break; fi
  if grep -aq "KALEBOS-SELFTEST: PASS" "$OUT/serial.log" 2>/dev/null && grep -aq "KALEBOS-GUI-READY" "$OUT/serial.log" 2>/dev/null; then RESULT=pass; break; fi
  kill -0 $QP 2>/dev/null || { RESULT=exited; break; }
done
echo "screendump $OUT/shot.ppm" | socat - UNIX-CONNECT:"$OUT/mon.sock" >/dev/null 2>&1; sleep 1
convert "$OUT/shot.ppm" "$OUT/shot.png" 2>/dev/null || true
echo quit | socat - UNIX-CONNECT:"$OUT/mon.sock" >/dev/null 2>&1
sleep 1; kill $QP 2>/dev/null; wait $QP 2>/dev/null
echo "--- serial log (selftest lines) ---"; grep -a "ok  \|FAIL\|KALEBOS-" "$OUT/serial.log" | sed 's/\r//' | tail -30
echo "result: $RESULT after ${SECS}s ($ACCEL)"
[ "$RESULT" = pass ]
