#!/bin/sh
# Build rmdsetup_<ver>_all.deb without dpkg (needs: python pip+setuptools+wheel, ar, tar, xz, unzip).
# Usage: packaging/build-deb.sh [outdir]   (default: ./dist)
set -eu
root=$(cd "$(dirname "$0")/.." && pwd)
out=${1:-$root/dist}
ver=$(python -c "import re;print(re.search(r'version = \"(.+?)\"',open('$root/pyproject.toml').read()).group(1))")
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
pkg=$work/pkg

# build from a clean export of HEAD (a stray ./build dir shadows the "build" module and pollutes wheels)
mkdir "$work/src" && git -C "$root" archive HEAD | tar -x -C "$work/src"
(cd "$work/src" && python -I -m pip wheel --no-build-isolation --no-deps -q -w "$work/whl" .)
mkdir -p "$pkg/usr/lib/python3/dist-packages" "$pkg/usr/bin" "$pkg/DEBIAN" \
         "$pkg/usr/lib/udev/rules.d" "$pkg/usr/share/applications" "$pkg/usr/share/doc/rmdsetup"
unzip -q "$work"/whl/*.whl -d "$pkg/usr/lib/python3/dist-packages"

printf '#!/usr/bin/python3\nimport sys\nfrom rmdsetup.cli import main\nsys.exit(main())\n' > "$pkg/usr/bin/rmdsetup"
printf '#!/usr/bin/python3\nimport sys\nfrom rmdsetup.gui.app import main\nsys.exit(main())\n' > "$pkg/usr/bin/rmdsetup-gui"
chmod 755 "$pkg/usr/bin/rmdsetup" "$pkg/usr/bin/rmdsetup-gui"
install -m644 "$root/packaging/99-usbcan-z.rules" "$pkg/usr/lib/udev/rules.d/"
install -m644 "$root/packaging/rmdsetup.desktop" "$pkg/usr/share/applications/"
install -m644 "$root/README.md" "$pkg/usr/share/doc/rmdsetup/"
find "$pkg" -name __pycache__ -prune -exec rm -rf {} +

size=$(du -sk "$pkg" | cut -f1)
cat > "$pkg/DEBIAN/control" <<CTL
Package: rmdsetup
Version: $ver
Section: electronics
Priority: optional
Architecture: all
Installed-Size: $size
Depends: python3 (>= 3.11), python3-usb, python3-serial
Recommends: python3-pyside6.qtwidgets, python3-pyqtgraph, python3-openpyxl
Maintainer: sO-Ohan <82870877+sO-Ohan@users.noreply.github.com>
Homepage: https://github.com/sO-Ohan/myactuator-linux
Description: Native Linux setup tool for MyActuator RMD motors
 CAN (SocketCAN), USBCAN-Z, RS485 and simulator transports. CLI (rmdsetup)
 and GUI (rmdsetup-gui). Backs up before writing; risky parameters locked.
CTL
printf '#!/bin/sh\nset -e\nif [ -x /usr/bin/udevadm ]; then udevadm control --reload-rules 2>/dev/null || true; fi\nexit 0\n' > "$pkg/DEBIAN/postinst"
chmod 755 "$pkg/DEBIAN/postinst"

# deb = ar archive: debian-binary, control.tar.xz, data.tar.xz (root-owned)
cd "$work"
printf '2.0\n' > debian-binary
tar --owner=0 --group=0 --numeric-owner -C "$pkg/DEBIAN" -cJf control.tar.xz .
tar --owner=0 --group=0 --numeric-owner --exclude=./DEBIAN -C "$pkg" -cJf data.tar.xz .
mkdir -p "$out"
deb=$out/rmdsetup_${ver}_all.deb
rm -f "$deb"
ar rc "$deb" debian-binary control.tar.xz data.tar.xz
echo "$deb"
