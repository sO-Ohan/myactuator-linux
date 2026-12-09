#!/bin/sh
# Runs inside an ubuntu:22.04 container (glibc 2.35 baseline, so the bundle runs on Ubuntu 22.04+/Debian 12+).
set -eu
export DEBIAN_FRONTEND=noninteractive
apt-get update -qq
# Qt libs must be present here: PyInstaller's PySide6 hook loads Qt to find its plugins and silently bundles none without them
apt-get install -y -qq --no-install-recommends python3-pip ca-certificates binutils libusb-1.0-0 \
  libglib2.0-0 libegl1 libgl1 libfontconfig1 libfreetype6 libdbus-1-3 libx11-6 libx11-xcb1 libxkbcommon0 libxkbcommon-x11-0 \
  libxcb1 libxcb-cursor0 libxcb-icccm4 libxcb-image0 libxcb-keysyms1 libxcb-randr0 libxcb-render-util0 libxcb-shape0 \
  libxcb-xinerama0 libxcb-xkb1 libxcb-shm0 libxcb-sync1 libxcb-xfixes0 libbrotli1 >/dev/null
pip install -q uv
uv venv -q --python 3.12 /opt/venv
uv pip install -q --python /opt/venv/bin/python pyinstaller pyside6 pyqtgraph openpyxl pyusb pyserial numpy
cd /work/src
/opt/venv/bin/pyinstaller --noconfirm --log-level WARN --distpath /work/out --workpath /work/build packaging/rmdsetup.spec
# fail the build if Qt plugins were not collected
find /work/out/rmdsetup -name 'libqxcb.so' | grep -q . || { echo 'ERROR: Qt xcb platform plugin missing from bundle' >&2; exit 1; }
find /work/out/rmdsetup -name 'libqoffscreen.so' | grep -q . || { echo 'ERROR: Qt offscreen platform plugin missing from bundle' >&2; exit 1; }
