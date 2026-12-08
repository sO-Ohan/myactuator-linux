"""rmdsetup command-line tool."""
from __future__ import annotations

import argparse
import json
import logging
import struct
import sys
import time

from . import __version__
from .params import BY_IDX, BY_KEY, GROUPS, group_params
from .protocol import Motor, MotorError, NoReply, open_link, open_transport, scan
from .transports.base import CanFrame, TransportError


def _param(token: str):
    if token in BY_KEY:
        return BY_KEY[token]
    try:
        return BY_IDX[int(token, 0)]
    except (ValueError, KeyError):
        raise SystemExit(f"unknown parameter '{token}' (use a key from `rmdsetup params` or an index like 0x0C)")


def _confirm(msg: str, yes: bool) -> None:
    if yes:
        return
    if not sys.stdin.isatty():
        raise SystemExit(f"{msg}\nrefusing without --yes")
    if input(f"{msg}\ntype 'yes' to continue: ").strip() != "yes":
        raise SystemExit("aborted")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="rmdsetup", description="MyActuator RMD setup tool (native Linux)")
    ap.add_argument("-i", "--iface", default="socketcan:can0",
                    help="socketcan:<if> | usbcanz[:n] | rs485:<port> | sim (default socketcan:can0)")
    ap.add_argument("--id", type=int, default=1, help="motor ID (default 1)")
    ap.add_argument("-v", "--verbose", action="count", default=0)
    ap.add_argument("--read-only", action="store_true",
                    help="refuse every non-read frame before it is sent (motor off/stop still allowed)")
    ap.add_argument("--version", action="version", version=__version__)
    sub = ap.add_subparsers(dest="cmd", required=True)

    sub.add_parser("params", help="list known parameters")
    sub.add_parser("scan", help="find motors on the bus (IDs 1-32)")
    sub.add_parser("info", help="motor info")
    g = sub.add_parser("get", help="read params: group name, key or index")
    g.add_argument("what", nargs="*", default=list(GROUPS))
    s = sub.add_parser("set", help="write params key=value ... then save like the vendor tool")
    s.add_argument("pairs", nargs="+")
    s.add_argument("--risky", action="store_true", help="allow risky params (pole pairs, encoder, ...)")
    s.add_argument("-y", "--yes", action="store_true")
    sub.add_parser("dump", help="all params as JSON to stdout")
    sub.add_parser("backup", help="save all params to ~/.local/share/rmdsetup/backups")
    r = sub.add_parser("restore", help="write params from a backup JSON")
    r.add_argument("file")
    r.add_argument("--groups", default="", help="comma list, default all except info")
    r.add_argument("--risky", action="store_true")
    r.add_argument("-y", "--yes", action="store_true")
    c = sub.add_parser("calibrate", help="encoder calibration (ROTOR MOVES)")
    c.add_argument("--current", type=float, help="calibration current A (default: motor's 0x0E)")
    c.add_argument("-y", "--yes", action="store_true")
    z = sub.add_parser("zero", help="current position = 0 (0x64, ROM, reboot); --read / --restore OFFSET")
    z.add_argument("--read", action="store_true", help="only read the zero offset (0x62)")
    z.add_argument("--restore", type=int, help="write this zero offset back (0x63), e.g. the old one printed before")
    z.add_argument("-y", "--yes", action="store_true")
    i = sub.add_parser("set-id", help="change CAN ID, reboot")
    i.add_argument("new_id", type=int)
    i.add_argument("-y", "--yes", action="store_true")
    m = sub.add_parser("monitor", help="live status")
    m.add_argument("--hz", type=float, default=5)
    run = sub.add_parser("run", help="motion: current A | speed RPM | pos DEG RPM | inc DEG RPM")
    run.add_argument("mode", choices=["current", "speed", "pos", "inc"])
    run.add_argument("values", type=float, nargs="+")
    run.add_argument("--force", action="store_true", help="send even if the target is outside the travel limit")
    sub.add_parser("off", help="motor off (0x80)")
    br = sub.add_parser("brake", help="holding brake: release (0x77) / lock (0x78)")
    br.add_argument("action", choices=["release", "lock"])
    sub.add_parser("reboot", help="system reset (0x76)")
    raw = sub.add_parser("raw", help="send raw 8-byte command, print reply: e.g. `raw 9a`")
    raw.add_argument("hex", nargs="+")
    raw.add_argument("--no-wait", action="store_true")
    b = sub.add_parser("bridge", help="bridge a non-SocketCAN interface (e.g. usbcanz) to a SocketCAN iface")
    b.add_argument("to", help="SocketCAN interface, e.g. vcan0")
    sm = sub.add_parser("sim", help="simulate motors on a SocketCAN interface")
    sm.add_argument("iface")
    sm.add_argument("--ids", default="1")
    sm.add_argument("--extended", action="store_true")
    sub.add_parser("usb-info", help="USBCAN-Z board info")
    a = ap.parse_args(argv)
    logging.basicConfig(level=logging.WARNING - 10 * a.verbose, format="%(levelname)s %(name)s: %(message)s")

    try:
        return _dispatch(a)
    except (MotorError, TransportError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 1


def _dispatch(a) -> int:  # noqa: C901 - flat command switch
    if a.cmd == "params":
        for gname, title in GROUPS.items():
            print(f"[{gname}] {title}")
            for p in group_params(gname, True):
                flags = ("R" if p.risky else " ") + ("X" if p.extended else " ")
                print(f"  0x{p.idx:02X} {flags} {p.key:<26} {p.name} {('[' + p.unit + ']') if p.unit else ''}")
        print("flags: R = risky, X = extended firmware only")
        return 0
    if a.cmd == "sim":
        from .sim import run_socketcan_sim
        run_socketcan_sim(a.iface, [int(x) for x in a.ids.split(",")], a.extended, verbose=a.verbose > 0)
        return 0
    if a.cmd == "scan":
        t = open_transport(a.iface)
        found = scan(t)
        print("motors:", ", ".join(map(str, found)) or "none")
        return 0 if found else 1
    if a.cmd == "usb-info":
        from .transports.usbcanz import UsbCanZTransport
        t = UsbCanZTransport(int(a.iface.partition(":")[2] or 0) if a.iface.startswith("usbcanz") else 0)
        print(json.dumps(t.info, indent=2))
        t.close()
        return 0
    if a.cmd == "bridge":
        return _bridge(a)

    link = open_link(a.iface, a.id)
    link.read_only = a.read_only
    if a.verbose:
        link.trace = lambda d, b: print(f"  {d} {b.hex(' ')}", file=sys.stderr)
    mot = Motor(link)
    try:
        if a.cmd == "info":
            inf = mot.read_info()
            for k, v in inf.__dict__.items():
                print(f"{k:16} {hex(v) if k == 'variant' else v}")
            print(f"{'extended':16} {inf.extended}")
        elif a.cmd == "get":
            for w in a.what:
                if w in GROUPS:
                    vals = mot.read_group(w)
                    print(f"[{w}]")
                    for k, v in vals.items():
                        p = BY_KEY[k]
                        print(f"  0x{p.idx:02X} {k:<26} {p.display(v):>12} {p.unit}")
                else:
                    p = _param(w)
                    print(f"0x{p.idx:02X} {p.key} = {p.display(mot.read_param(p.idx))} {p.unit}")
        elif a.cmd == "dump":
            print(json.dumps(mot.read_all(), indent=2, default=str))
        elif a.cmd == "backup":
            print(mot.backup("manual"))
        elif a.cmd == "set":
            by_group: dict[str, dict[str, float]] = {}
            for pair in a.pairs:
                k, _, v = pair.partition("=")
                p = _param(k)
                by_group.setdefault(p.group, {})[p.key] = float(v)
            if any(BY_KEY[k].risky for g in by_group.values() for k in g):
                _confirm("You are changing RISKY parameters. A wrong value can make the motor unusable until "
                         "restored from backup.", a.yes)
            for g, vals in by_group.items():
                done = mot.write_group(g, vals, allow_risky=a.risky, progress=print)
                print(f"[{g}] written: {', '.join(done) or 'nothing changed'}")
        elif a.cmd == "restore":
            _confirm(f"Restore parameters from {a.file}?", a.yes)
            groups = [g for g in a.groups.split(",") if g] or None
            print(mot.restore(a.file, groups, allow_risky=a.risky, progress=print))
        elif a.cmd == "calibrate":
            _confirm("Encoder calibration: the rotor will turn by itself. Unload the output, keep hands clear.", a.yes)
            mot.backup("before-calibration")
            ok, res = mot.calibrate(a.current, progress=lambda pct, s: print(f"{pct:3d}% {s}"))
            print(f"result: {'OK' if ok else 'FAILED'} (0x12 = {res})")
            return 0 if ok else 1
        elif a.cmd == "zero":
            if a.read:
                print(f"zero offset {mot.read_zero_offset()} pulses, angle {mot.angle():+.2f} deg")
            elif a.restore is not None:
                _confirm(f"Write zero offset {a.restore} to ROM (motor OFF, reboot)?", a.yes)
                mot.write_zero_offset(a.restore)
                print(f"zero offset now {mot.read_zero_offset()}, angle {mot.angle():+.2f} deg")
            else:
                _confirm("Motor OFF, write the current position as zero to ROM (flash) and reboot?", a.yes)
                old, new = mot.set_zero_here()
                print(f"zero offset {old} -> {new}; angle now {mot.angle():+.2f} deg. Undo: zero --restore {old}")
        elif a.cmd == "set-id":
            _confirm(f"Change motor ID {a.id} -> {a.new_id}? Make sure no other motor uses {a.new_id}.", a.yes)
            mot.change_id(a.new_id)
            print(f"motor now answers on ID {a.new_id}")
        elif a.cmd == "monitor":
            while True:
                s = mot.live()
                print(f"angle {s.angle:10.2f}°  rotor {s.value_2b:8.1f} rpm  iq {s.value_2a:6.2f} A  {s.voltage:5.1f} V  "
                      f"T {s.temp}/{s.board_temp} °C  {', '.join(s.errors) or 'ok'}", flush=True)
                time.sleep(1 / a.hz)
        elif a.cmd == "run":
            v = a.values
            if a.mode == "current":
                mot.run_current(v[0])
            elif a.mode == "speed":
                mot.run_speed(v[0])
            elif a.mode in ("pos", "inc"):
                if len(v) < 2:
                    raise SystemExit("pos/inc need DEG and RPM")
                lim = mot.position_limits()
                target = v[0] if a.mode == "pos" else mot.angle() + v[0]
                if lim and not lim[0] - 0.01 <= target <= lim[1] + 0.01 and not a.force:
                    raise SystemExit(f"target {target:+.2f} deg is outside the motor travel limit "
                                     f"{lim[0]:+g}..{lim[1]:+g} deg (planning 0x1A/0x1B); the motor would stop at "
                                     f"the limit. Use --force to send anyway.")
                (mot.run_position if a.mode == "pos" else mot.run_increment)(v[0], v[1])
        elif a.cmd == "off":
            mot.motor_off()
        elif a.cmd == "brake":
            (mot.brake_release if a.action == "release" else mot.brake_lock)()
            print(f"brake {a.action}d")
        elif a.cmd == "reboot":
            mot.reboot()
        elif a.cmd == "raw":
            data = bytes.fromhex("".join(a.hex))
            rep = link.request(data, wait=not a.no_wait)
            if rep is not None:
                print(rep.hex(" "))
    except KeyboardInterrupt:
        pass
    except NoReply as e:
        print(f"error: {e}. Check ID, wiring, 120 Ω termination, bitrate 1 Mbit/s, motor power.", file=sys.stderr)
        return 2
    finally:
        link.close()
    return 0


def _bridge(a) -> int:
    from .transports.socketcan import SocketCanTransport
    import threading
    src = open_transport(a.iface)
    dst = SocketCanTransport(a.to)
    stop = threading.Event()

    def pump(x, y):
        while not stop.is_set():
            f = x.recv(0.2)
            if f is not None:
                y.send(f)

    th = [threading.Thread(target=pump, args=(src, dst), daemon=True),
          threading.Thread(target=pump, args=(dst, src), daemon=True)]
    for t in th:
        t.start()
    print(f"bridging {src.name} <-> {dst.name} (Ctrl-C to stop)")
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        stop.set()
    src.close()
    dst.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())


__all__ = ["main", "CanFrame", "struct"]
