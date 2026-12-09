#!/bin/sh
# Runs inside an ubuntu:22.04 container (glibc 2.35 baseline, so the bundle runs on Ubuntu 22.04+/Debian 12+).
set -eu
export DEBIAN_FRONTEND=noninteractive
apt-get update -qq
apt-get install -y -qq --no-install-recommends python3-pip ca-certificates binutils libusb-1.0-0 >/dev/null
pip install -q uv
uv venv -q --python 3.12 /opt/venv
uv pip install -q --python /opt/venv/bin/python pyinstaller pyside6 pyqtgraph openpyxl pyusb pyserial numpy
cd /work/src
/opt/venv/bin/pyinstaller --noconfirm --log-level WARN --distpath /work/out --workpath /work/build packaging/rmdsetup.spec
