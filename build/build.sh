#!/bin/bash
# Build the KalebOS live ISO. Needs: live-build (Debian's, >= 20230502), debootstrap,
# xorriso, squashfs-tools, mtools, grub-pc-bin, grub-efi-amd64-bin.  Run as root.
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
ROOT="$(dirname "$HERE")"
WORK="${WORK:-$HERE/work}"
mkdir -p "$WORK"
cd "$WORK"

# fresh copy of the config tree + the current source tree
rm -rf config auto
cp -a "$HERE/config" config
rm -rf config/includes.chroot/usr/lib/kalebos
mkdir -p config/includes.chroot/usr/lib/kalebos
cp -a "$ROOT/src/kaleb" "$ROOT/src/kalebos" config/includes.chroot/usr/lib/kalebos/
find config/includes.chroot/usr/lib/kalebos -name __pycache__ -prune -exec rm -rf {} +
cp -a "$ROOT/docs" config/includes.chroot/usr/lib/kalebos/docs

lb config noauto \
  --distribution bookworm \
  --architectures amd64 \
  --archive-areas "main non-free-firmware" \
  --mirror-bootstrap http://deb.debian.org/debian/ \
  --mirror-chroot http://deb.debian.org/debian/ \
  --mirror-binary http://deb.debian.org/debian/ \
  --security true --updates true \
  --binary-images iso-hybrid \
  --bootloaders syslinux,grub-efi \
  --linux-flavours amd64 \
  --memtest none \
  --apt-recommends false \
  --firmware-chroot false --firmware-binary false \
  --iso-application "KalebOS" --iso-publisher "KalebOS" --iso-volume "KALEBOS" \
  --bootappend-live "boot=live components quiet splash username=kaleb user-fullname=Kaleb hostname=kalebos" \
  --chroot-squashfs-compression-type zstd \
  --debian-installer live \
  --debian-installer-distribution bookworm \
  --cache true \
  "${@}"

lb build
ls -lh "$WORK"/*.iso
