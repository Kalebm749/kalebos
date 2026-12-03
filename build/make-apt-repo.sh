#!/bin/bash
# Turn a directory of .deb files into a flat apt repository (Packages.gz + Release, signed when APT_GPG_KEY_ID is set).
# usage: make-apt-repo.sh dir      then publish dir; users add:  deb [signed-by=/usr/share/keyrings/kalebos.gpg] https://<pages-url>/apt ./
set -euo pipefail
cd "$1"
dpkg-scanpackages --multiversion . /dev/null > Packages
gzip -9kf Packages
apt-ftparchive release . > Release
if [ -n "${APT_GPG_KEY_ID:-}" ]; then
  gpg --batch --yes --pinentry-mode loopback --default-key "$APT_GPG_KEY_ID" -abs -o Release.gpg Release
  gpg --batch --yes --pinentry-mode loopback --default-key "$APT_GPG_KEY_ID" --clearsign -o InRelease Release
  gpg --export "$APT_GPG_KEY_ID" > kalebos.gpg.pub
fi
ls
