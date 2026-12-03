#!/bin/bash
# Build kalebos-core_<version>_all.deb: the Kaleb language, the KalebOS shell, apps, IDE and examples, for any Debian 12 system.
# usage: make-deb.sh [outdir]      (needs dpkg-deb)
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"; ROOT="$(dirname "$HERE")"
OUT="${1:-$ROOT/dist}"; VERSION="$(cat "$ROOT/VERSION")"
T="$(mktemp -d)"; trap 'rm -rf "$T"' EXIT
P="$T/kalebos-core_${VERSION}_all"
mkdir -p "$P/DEBIAN" "$P/usr/lib/kalebos" "$P/usr/bin" "$P/usr/share/doc/kalebos-core"
cp -a "$ROOT/src/kaleb" "$ROOT/src/kalebos" "$P/usr/lib/kalebos/"
cp -a "$ROOT/docs" "$P/usr/lib/kalebos/docs"
find "$P" -name __pycache__ -prune -exec rm -rf {} +
echo "$VERSION" > "$P/usr/lib/kalebos/kalebos/VERSION"; echo "$VERSION" > "$P/usr/lib/kalebos/kaleb/VERSION"
cp "$HERE/config/includes.chroot/usr/bin/kaleb" "$HERE/config/includes.chroot/usr/bin/kalebos-session" "$P/usr/bin/"
chmod 755 "$P/usr/bin/"*
cp "$ROOT/LICENSE" "$P/usr/share/doc/kalebos-core/copyright"; cp "$ROOT/CHANGELOG.md" "$P/usr/share/doc/kalebos-core/"
SIZE=$(du -sk "$P/usr" | cut -f1)
cat > "$P/DEBIAN/control" <<CTL
Package: kalebos-core
Version: $VERSION
Section: misc
Priority: optional
Architecture: all
Depends: python3 (>= 3.11), python3-tk
Installed-Size: $SIZE
Maintainer: KalebOS <noreply@users.noreply.github.com>
Homepage: https://github.com/Kalebm749/kalebos
Description: Kaleb language and the KalebOS intent shell
 Kaleb is a Scala-flavoured language whose programs are electrical paths.
 This package installs the language (kaleb), the event Stream, the Lens,
 the Aero GUI shell (kalebos-session), 14 apps, the IDE and example programs.
CTL
cat > "$P/DEBIAN/postinst" <<'PST'
#!/bin/sh
set -e
python3 -m compileall -q /usr/lib/kalebos >/dev/null 2>&1 || true
exit 0
PST
chmod 755 "$P/DEBIAN/postinst"
mkdir -p "$OUT"
dpkg-deb --build --root-owner-group "$P" "$OUT/kalebos-core_${VERSION}_all.deb" >/dev/null
echo "$OUT/kalebos-core_${VERSION}_all.deb"
