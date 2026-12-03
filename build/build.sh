#!/bin/bash
# Build the KalebOS live ISO. Needs: live-build (Debian's, >= 20230502), debootstrap,
# xorriso, squashfs-tools, mtools, grub-pc-bin, grub-efi-amd64-bin.  Run as root.
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
ROOT="$(dirname "$HERE")"
WORK="${WORK:-$HERE/work}"
mkdir -p "$WORK"
cd "$WORK"

# Reproducibility: DEBIAN_MIRROR may be a snapshot.debian.org URL (then the security/updates suites are off, they are not in snapshots),
# and file times inside the image come from the last commit.
MIRROR="${DEBIAN_MIRROR:-http://deb.debian.org/debian/}"
case "$MIRROR" in *snapshot.debian.org*) SEC=false ;; *) SEC=true ;; esac
export SOURCE_DATE_EPOCH="${SOURCE_DATE_EPOCH:-$(git -C "$ROOT" log -1 --format=%ct 2>/dev/null || date +%s)}"

# fresh copy of the config tree + the current source tree
rm -rf config auto
cp -a "$HERE/config" config
rm -rf config/includes.chroot/usr/lib/kalebos
mkdir -p config/includes.chroot/usr/lib/kalebos
cp -a "$ROOT/src/kaleb" "$ROOT/src/kalebos" config/includes.chroot/usr/lib/kalebos/
find config/includes.chroot/usr/lib/kalebos -name __pycache__ -prune -exec rm -rf {} +
cp -a "$ROOT/docs" config/includes.chroot/usr/lib/kalebos/docs
VERSION="$(cat "$ROOT/VERSION")"
cp "$ROOT/VERSION" config/includes.chroot/usr/lib/kalebos/kalebos/VERSION
cp "$ROOT/VERSION" config/includes.chroot/usr/lib/kalebos/kaleb/VERSION

lb config noauto \
  --distribution bookworm \
  --architectures amd64 \
  --archive-areas "main non-free-firmware" \
  --mirror-bootstrap "$MIRROR" \
  --mirror-chroot "$MIRROR" \
  --mirror-binary "$MIRROR" \
  --security "$SEC" --updates "$SEC" \
  --binary-images iso-hybrid \
  --bootloaders syslinux,grub-efi \
  --linux-flavours amd64 \
  --memtest none \
  --apt-recommends false \
  --firmware-chroot false --firmware-binary false \
  --image-name "kalebos-$VERSION" --iso-application "KalebOS" --iso-publisher "KalebOS" --iso-volume "KALEBOS" \
  --bootappend-live "boot=live components quiet splash username=kaleb user-fullname=Kaleb hostname=kalebos" \
  --chroot-squashfs-compression-type zstd \
  --debian-installer live \
  --debian-installer-distribution bookworm \
  --cache true \
  "${@}"

lb build
ISO="$(ls "$WORK"/*.iso | head -1)"
OUT="${OUT:-$ROOT/dist}"
mkdir -p "$OUT"
mv "$ISO" "$OUT/kalebos-$VERSION-amd64.iso"
[ -f "$WORK"/*.packages ] && cp "$WORK"/*.packages "$OUT/kalebos-$VERSION-amd64.packages" || true
(cd "$OUT" && sha256sum "kalebos-$VERSION-amd64.iso" > "kalebos-$VERSION-amd64.iso.sha256")
ls -lh "$OUT"
