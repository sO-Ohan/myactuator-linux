# rmdsetup: native Linux setup tool for MyActuator RMD motors

A native Linux replacement for the Windows-only *MYACTUATOR Setup Software V4.0* (GUI + CLI + Python
library). The vendor tool's protocol was reverse-engineered (with MyActuator's permission) and
cross-checked against MyActuator's official CAN protocol V4.4. Not an official MyActuator product.

**Status:** tested on real RMD-X4-P36-36 and RH25-100 motors over a PEAK PCAN-USB (SocketCAN): reads,
RAM writes, motion, motor watchdog (0xB3). The USBCAN-Z libusb driver is only tested against a fake device.

## What it does
- Reads motor info, the encoder/calibration group, PID, protection, planning and motor parameters,
  using the vendor tool's generic `C0` parameter command.
- Saves each group with the same sequence the vendor tool uses (`C0` writes, then `C2`/`C1`/reboot).
- Runs encoder calibration (`0x19`), set zero (`0x64`) and CAN ID change (`0x20 05`).
- Shows live status (angle, `0x2A`/`0x2B`, voltage, temperatures, brake, 12 error flags) with plots.
- Motion: current, speed, position and increment modes, a reciprocating test, and brake release/lock.
- XLSX and JSON import/export.

## Safety rails ("don't brick it")
- Before the first write of a session, all parameters are backed up automatically to
  `~/.local/share/rmdsetup/backups/*.json`. Restore with `rmdsetup restore FILE` or the GUI.
- Only values that actually changed are written, so flash isn't rewritten for nothing.
- Risky parameters (pole pairs, encoder resolution, phase order, direction, calibration value,
  current-sense resistor, current limits, EtherCAT and thermistor switches) are locked. To change them,
  use `--risky --yes` in the CLI or tick "Unlock risky edits" in the GUI.
- Range checks run before anything is sent.
- The GUI asks for confirmation and lists every value it is about to write.

## Interfaces
| URL | Hardware |
|---|---|
| `socketcan:can0` | any SocketCAN adapter (CANable/candleLight, PCAN, Jetson mttcan), or `vcan0` |
| `usbcanz:0` | MyActuator USBCAN-Z (ZLG USBCAN-I protocol, USB 0471:1200) via libusb, no kernel driver |
| `rs485:/dev/ttyUSB0` | RS485 motors (115200 8N1, Modbus CRC) |
| `sim` | built-in simulated motor |

SocketCAN setup: `sudo ip link set can0 up type can bitrate 1000000`. The bus needs 120 Ω at both ends.

USBCAN-Z permissions: install `packaging/99-usbcan-z.rules` to `/etc/udev/rules.d/`, then run
`udevadm control --reload && udevadm trigger`. To use the dongle from other tools (candump, ROS):
`rmdsetup -i usbcanz bridge vcan0`.

## Usage
```
rmdsetup-gui                              # GUI (pick the interface in the top bar)
python -m rmdsetup.gui.app --sim          # GUI with the simulator preselected
rmdsetup -i socketcan:can0 scan
rmdsetup -i socketcan:can0 --id 1 info
rmdsetup --id 1 get pid protection
rmdsetup --id 1 set over_voltage=50       # backup, write, C1
rmdsetup --id 1 set pole_pairs=14 --risky --yes
rmdsetup --id 1 calibrate                 # rotor moves
rmdsetup --id 1 set-id 2
rmdsetup --id 1 monitor
rmdsetup --id 1 run pos 90 30             # 90 deg at 30 rpm (vendor scaling: rpm / reduction ratio)
rmdsetup --id 1 brake release
rmdsetup -i sim params                    # list all parameters
rmdsetup sim vcan0 --ids 1,2              # simulated motors on vcan0
```
Without installing, replace `rmdsetup` with `python -m rmdsetup.cli` (run from this directory).

## Install (Arch)
`makepkg -si` in this directory. It needs `python-build` and `python-installer`. It installs the
`rmdsetup` and `rmdsetup-gui` commands, the udev rule and a desktop entry.

## Tests
`QT_QPA_PLATFORM=offscreen python -m pytest`. The vcan test needs `vcan0` up:
`sudo modprobe vcan && sudo ip link add vcan0 type vcan && sudo ip link set vcan0 up`.

## First session on real hardware (checklist)
1. Bench supply with current limit, motor unloaded, 120 Ω termination.
2. `rmdsetup -i usbcanz usb-info`: confirms the USB protocol (board info replies).
   If it fails, run `lsusb -v -d 0471:1200` and keep the output.
3. `rmdsetup -i usbcanz scan`, then `info`, then `dump > first.json`. This is the reference
   backup of factory values.
4. Check the open items: what `0x2A`/`0x2B` hold (spin with `run speed`), what `C2` does,
   whether the `0x180+ID` frames appear, and how the `0x20 05` ID change behaves.
5. Only then try writes on a non-risky parameter, read it back, and restore it.
