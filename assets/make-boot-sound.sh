#!/bin/bash
# Synthesises the KalebOS boot chime: a sparkle arpeggio + a pitched-up cute voice saying "KALEBOS".
# Needs: espeak-ng, sox.   Output: boot.wav (44.1 kHz stereo)
set -e
cd "$(dirname "$0")"
T=$(mktemp -d)
# the voice: bright female espeak voice, high pitch, slightly slow; then shifted up and given sparkle
espeak-ng -v en-us+f4 -p 99 -s 128 -g 4 -w "$T/v.wav" "Kaleb, O, S!"
sox "$T/v.wav" -r 44100 -c 2 "$T/v2.wav" pitch 380 equalizer 3200 1.2q 6 treble 4 gain -n -3 \
    reverb 25 50 60 fade t 0.01 0 0.25
# sparkle arpeggio (C6 E6 G6 C7)
n=0
for f in 1046.5 1318.5 1568.0 2093.0; do
  sox -n -r 44100 -c 2 "$T/n$n.wav" synth 0.16 sine $f fade t 0.005 0.16 0.14 gain -9 reverb 30
  n=$((n+1))
done
# a soft final shimmer
sox -n -r 44100 -c 2 "$T/end.wav" synth 0.9 sine 2093 sine 2637 sine 3136 fade t 0.02 0.9 0.8 gain -16 reverb 60
sox "$T/n0.wav" "$T/n1.wav" "$T/n2.wav" "$T/n3.wav" "$T/v2.wav" "$T/chain.wav"
# end shimmer overlaps the tail of the voice
sox -m "$T/chain.wav" "|sox $T/end.wav -p pad $(soxi -D $T/chain.wav | awk '{printf "%.2f", $1-0.7}') 0" -b 16 boot.wav norm -2
rm -rf "$T"
soxi boot.wav
