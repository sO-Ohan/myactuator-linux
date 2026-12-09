#!/bin/sh
# Self-contained .deb: bundles Python, PySide6, pyqtgraph, openpyxl, pyusb, pyserial (amd64, glibc >= 2.35).
# Needs: podman, git, ar, tar, xz.  Usage: packaging/build-deb-standalone.sh [outdir]  (default ./dist)
set -eu
root=$(cd "$(dirname "$0")/.." && pwd)
out=${1:-$root/dist}
ver=$(python -c "import re;print(re.search(r'version = \"(.+?)\"',open('$root/pyproject.toml').read()).group(1))")
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
mkdir "$work/src" && git -C "$root" archive HEAD | tar -x -C "$work/src"
podman run --rm -v "$work:/work:Z" docker.io/library/ubuntu:22.04 sh /work/src/packaging/standalone-inner.sh

pkg=$work/pkg
mkdir -p "$pkg/opt" "$pkg/usr/bin" "$pkg/DEBIAN" "$pkg/usr/lib/udev/rules.d" "$pkg/usr/share/applications"
cp -a "$work/out/rmdsetup" "$pkg/opt/rmdsetup"
ln -s /opt/rmdsetup/rmdsetup "$pkg/usr/bin/rmdsetup"
ln -s /opt/rmdsetup/rmdsetup-gui "$pkg/usr/bin/rmdsetup-gui"
install -m644 "$root/packaging/99-usbcan-z.rules" "$pkg/usr/lib/udev/rules.d/"
install -m644 "$root/packaging/rmdsetup.desktop" "$pkg/usr/share/applications/"
size=$(du -sk "$pkg" | cut -f1)
cat > "$pkg/DEBIAN/control" <<CTL
Package: rmdsetup-standalone
Version: $ver
Section: electronics
Priority: optional
Architecture: amd64
Installed-Size: $size
Depends: libc6 (>= 2.35), libglib2.0-0, libegl1, libgl1, libfontconfig1, libdbus-1-3, libxkbcommon0, libxkbcommon-x11-0, libx11-6, libxcb1, libxcb-cursor0
Conflicts: rmdsetup
Replaces: rmdsetup
Maintainer: sO-Ohan <82870877+sO-Ohan@users.noreply.github.com>
Homepage: https://github.com/sO-Ohan/myactuator-linux
Description: Native Linux setup tool for MyActuator RMD motors (self-contained)
 Bundles Python, Qt (PySide6), pyqtgraph, openpyxl, pyusb and pyserial under
 /opt/rmdsetup, so no Python packages are needed. CLI (rmdsetup) and GUI
 (rmdsetup-gui).
CTL
printf '#!/bin/sh\nset -e\nif [ -x /usr/bin/udevadm ]; then udevadm control --reload-rules 2>/dev/null || true; fi\nexit 0\n' > "$pkg/DEBIAN/postinst"
chmod 755 "$pkg/DEBIAN/postinst"
cd "$work"
printf '2.0\n' > debian-binary
tar --owner=0 --group=0 --numeric-owner -C "$pkg/DEBIAN" -cJf control.tar.xz .
tar --owner=0 --group=0 --numeric-owner --exclude=./DEBIAN -C "$pkg" -cf - . | xz -T0 -6 > data.tar.xz
mkdir -p "$out"
deb=$out/rmdsetup-standalone_${ver}_amd64.deb
rm -f "$deb"
ar rc "$deb" debian-binary control.tar.xz data.tar.xz
echo "$deb"
