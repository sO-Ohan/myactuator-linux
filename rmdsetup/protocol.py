"""MyActuator setup protocol: links (CAN / RS485) and the high-level Motor API.

Mirrors MYACTUATOR Setup Software V4.0 behaviour (see PROTOCOL.md) with extra safety:
reads retry, writes only touch changed values, and every write session is backed up first.
"""
from __future__ import annotations

import json
import logging
import os
import struct
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from .params import (BY_IDX, FUNCTION_CONTROL_WRITE, GROUP_POST, GROUPS, PARAMS, VARIANT_EXTENDED, Param,
                     decode_errors, group_params)
from .transports.base import CanFrame, Transport, TransportError

log = logging.getLogger(__name__)



class MotorError(Exception):
    pass


class NoReply(MotorError):
    pass


def modbus_crc(data: bytes) -> int:
    crc = 0xFFFF
    for b in data:
        crc ^= b
        for _ in range(8):
            crc = (crc >> 1) ^ 0xA001 if crc & 1 else crc >> 1
    return crc


# ------------------------------------------------------------------------------------------
# Links: request/response for one motor ID
# ------------------------------------------------------------------------------------------
class Link:
    motor_id: int
    trace: Callable[[str, bytes], None] | None = None

    def request(self, data: bytes, wait: bool = True, timeout: float | None = None) -> bytes | None:
        raise NotImplementedError

    def set_motor_id(self, motor_id: int) -> None:
        self.motor_id = motor_id

    def close(self) -> None:
        pass

    def _trace(self, direction: str, data: bytes) -> None:
        if self.trace:
            self.trace(direction, data)

    #: when True, every frame that is not on the read whitelist is refused before it is sent
    read_only: bool = False

    def _guard(self, data: bytes) -> None:
        # 0x80 motor off / 0x81 stop are always allowed: they can only make the motor safer
        if self.read_only and not _is_read(data) and not (data[0] in (0x80, 0x81) and not any(data[1:])):
            raise ReadOnlyError(f"read-only mode: refused {data.hex(' ')} (enable writes first)")


def _is_read(d: bytes) -> bool:
    """Strict whitelist of frames that only read. Anything else is a write, a motion or unknown."""
    d = bytes(d).ljust(8, b"\0")
    if d[0] in (0x62, 0x92, 0x9A, 0x9C, 0x9D, 0xB2):          # documented status/angle/firmware reads
        return not any(d[1:])
    if d[0] == 0xC0:                                     # C0 00 idx 01 00 00 00 00 (vendor getter)
        return d[1] == 0 and d[3] == 1 and not any(d[4:])
    if d[0] == 0xB5:                                     # B5 01 part: read motor name
        return d[1] == 1 and 1 <= d[2] <= 3 and not any(d[3:])
    if d[0] == 0x19:                                     # 19 00: calibration state poll (19 01 STARTS calibration)
        return not any(d[1:])
    return False


class ReadOnlyError(MotorError):
    """A non-read frame was refused because the link is in read-only mode."""


def _matches(req: bytes, rep: bytes) -> bool:
    if rep[0] != req[0]:
        return False
    if req[0] == 0xC0:
        return rep[2:4] == req[2:4]
    return True


class CanLink(Link):
    """CAN: request to 0x140+ID, reply from 0x240+ID (vendor waits 4 x 15 ms, no resend)."""

    def __init__(self, transport: Transport, motor_id: int, timeout: float = 0.06, read_retries: int = 2):
        self.transport = transport
        self.motor_id = motor_id
        self.timeout = timeout
        self.read_retries = read_retries
        self.lock = threading.RLock()

    def request(self, data: bytes, wait: bool = True, timeout: float | None = None,
                reply_id: int | None = None) -> bytes | None:
        data = bytes(data).ljust(8, b"\0")
        self._guard(data)
        tries = 1 + (self.read_retries if _is_read(data) else 0)
        rid = 0x240 + (reply_id if reply_id is not None else self.motor_id)
        with self.lock:
            for attempt in range(tries):
                self.transport.drain()
                self.transport.send(CanFrame(0x140 + self.motor_id, data))
                self._trace("TX", data)
                if data[0] in (0x20, 0xC1):
                    time.sleep(0.05)  # vendor delay after function control / save
                if not wait:
                    return None
                deadline = time.monotonic() + (timeout or self.timeout)
                while (left := deadline - time.monotonic()) > 0:
                    f = self.transport.recv(left)
                    if f is None:
                        break
                    if f.extended or f.can_id != rid or len(f.data) < 8:
                        continue
                    if _matches(data, f.data):
                        self._trace("RX", f.data)
                        return f.data
                log.debug("no reply to %s (attempt %d)", data.hex(" "), attempt + 1)
        raise NoReply(f"motor {self.motor_id}: no reply to cmd 0x{data[0]:02X} ({data.hex(' ')})")


class Rs485Link(Link):
    """RS485: `3E ID 08 cmd b1..b7 crcLo crcHi`, Modbus CRC16, 115200 8N1, 3 tries with resend."""

    def __init__(self, port: str, motor_id: int, baud: int = 115200, timeout: float = 0.05):
        import serial  # pyserial
        self.ser = serial.Serial(port, baud, bytesize=8, parity="N", stopbits=1, timeout=timeout)
        self.motor_id = motor_id
        self.timeout = timeout
        self.lock = threading.RLock()

    def _packet(self, data: bytes) -> bytes:
        body = bytes([0x3E, self.motor_id & 0xFF, 0x08]) + data
        crc = modbus_crc(body)
        return body + bytes([crc & 0xFF, crc >> 8])

    def request(self, data: bytes, wait: bool = True, timeout: float | None = None,
                reply_id: int | None = None) -> bytes | None:
        data = bytes(data).ljust(8, b"\0")
        self._guard(data)
        pkt = self._packet(data)
        rid = reply_id if reply_id is not None else self.motor_id
        with self.lock:
            for _ in range(3):
                self.ser.reset_input_buffer()
                self.ser.write(pkt)
                self._trace("TX", data)
                if data[0] in (0x20, 0xC1):
                    time.sleep(0.05)
                if not wait:
                    return None
                buf = b""
                deadline = time.monotonic() + (timeout or self.timeout) * 4
                while time.monotonic() < deadline:
                    buf += self.ser.read(64)
                    for i in range(len(buf) - 12):
                        p = buf[i:i + 13]
                        if p[0] == 0x3E and p[1] == rid and p[2] == 8 and p != pkt \
                                and modbus_crc(p[:11]) == p[11] | p[12] << 8 and _matches(data, p[3:11]):
                            self._trace("RX", p[3:11])
                            return p[3:11]
        raise NoReply(f"motor {self.motor_id}: no RS485 reply to cmd 0x{data[0]:02X}")

    def close(self) -> None:
        self.ser.close()


# ------------------------------------------------------------------------------------------
# Transport factory
# ------------------------------------------------------------------------------------------
def open_link(url: str, motor_id: int) -> Link:
    """url: socketcan:<iface> | usbcanz[:<n>] | rs485:<port> | sim[:<ids>]"""
    kind, _, arg = url.partition(":")
    if kind == "rs485":
        return Rs485Link(arg or "/dev/ttyUSB0", motor_id)
    return CanLink(open_transport(url), motor_id)


def open_transport(url: str) -> Transport:
    kind, _, arg = url.partition(":")
    if kind == "socketcan":
        from .transports.socketcan import SocketCanTransport
        return SocketCanTransport(arg or "can0")
    if kind == "usbcanz":
        from .transports.usbcanz import UsbCanZTransport
        return UsbCanZTransport(int(arg or 0))
    if kind == "sim":
        from .sim import SimMotor, SimTransport
        ids = [int(x) for x in arg.split(",")] if arg else [1]
        return SimTransport([SimMotor(i) for i in ids])
    raise TransportError(f"unknown interface '{url}' (socketcan:<if> | usbcanz[:n] | rs485:<port> | sim)")


# ------------------------------------------------------------------------------------------
# Motor API
# ------------------------------------------------------------------------------------------
@dataclass
class MotorInfo:
    motor_id: int
    variant: int = 0
    motor_number: float = 0
    name: str = ""
    firmware: int = 0
    factory_time: int = 0
    reduction_ratio: float = 1.0
    calibrated: bool | None = None
    angle: float | None = None

    @property
    def extended(self) -> bool:
        return self.variant == VARIANT_EXTENDED


@dataclass
class Status:
    angle: float | None = None
    value_2b: float | None = None   # idx 0x2B: rotor speed, rpm (verified on X4-36)
    value_2a: float | None = None   # idx 0x2A: q-axis current, A (verified, = 0x9C iq)
    voltage: float | None = None
    temp: int | None = None
    board_temp: int | None = None   # 0x9A DATA[2]: MOS / power-stage temperature (V4.4 doc)
    brake_released: bool | None = None  # 0x9A DATA[3]
    error_state: int = 0
    errors: list[str] = field(default_factory=list)
    t: float = field(default_factory=time.monotonic)


def backup_dir() -> Path:
    base = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local/share"))
    d = base / "rmdsetup" / "backups"
    d.mkdir(parents=True, exist_ok=True)
    return d


class Motor:
    def __init__(self, link: Link):
        self.link = link
        self.info: MotorInfo | None = None
        self._backed_up = False

    @property
    def motor_id(self) -> int:
        return self.link.motor_id

    # ---- raw -----------------------------------------------------------------------------
    def cmd(self, *data: int, wait: bool = True, timeout: float | None = None) -> bytes | None:
        return self.link.request(bytes(data), wait=wait, timeout=timeout)

    def read_param(self, idx: int) -> float:
        rep = self.cmd(0xC0, 0, idx, 1)
        return struct.unpack_from("<f", rep, 4)[0]

    def read_param_raw(self, idx: int) -> int:
        rep = self.cmd(0xC0, 0, idx, 1)
        return struct.unpack_from("<I", rep, 4)[0]

    def write_param(self, idx: int, value: float) -> None:
        p = BY_IDX.get(idx)
        if p is not None:
            value = p.coerce(value)
            if p.lo is not None and value < p.lo or p.hi is not None and value > p.hi:
                raise MotorError(f"{p.name}: {value} outside safe range [{p.lo}, {p.hi}]")
        if idx in FUNCTION_CONTROL_WRITE:
            self.function_control(FUNCTION_CONTROL_WRITE[idx], int(value))
            return
        self.cmd(0xC0, 0, idx, 0, *struct.pack("<f", float(value)))

    def save_flash(self) -> None:
        """C1: commit parameters to flash (limited write cycles - do not call in loops)."""
        self.cmd(0xC1)

    def c2(self) -> None:
        self.cmd(0xC2)

    def reboot(self) -> None:
        self.cmd(0x76, wait=False)

    def function_control(self, index: int, value: int, b2: int = 0) -> bytes | None:
        return self.cmd(0x20, index, b2, 0, *struct.pack("<I", value & 0xFFFFFFFF))

    # ---- info ----------------------------------------------------------------------------
    def read_info(self) -> MotorInfo:
        info = MotorInfo(self.motor_id)
        info.variant = self.read_param_raw(0x3A)
        info.motor_number = self.read_param(0x01)
        name = ""
        for part in (1, 2, 3):
            rep = self.cmd(0xB5, 1, part)
            name += rep[3:8].split(b"\0")[0].decode(errors="replace").lstrip(" ")
        info.name = name.strip()
        info.firmware = struct.unpack_from("<I", self.cmd(0xB2), 4)[0]
        info.factory_time = int(round(self.read_param(0x02)))
        info.reduction_ratio = self.read_param(0x03)
        try:
            info.angle = self.angle()
        except NoReply:
            pass
        # calibration state (0x19 00) is not read here: it is a vendor-private command the vendor app only
        # sends during calibration; connect sticks to commands the vendor app itself sends on connect.
        self.info = info
        return info

    def write_name(self, name: str) -> None:
        raw = name.encode()[:15].ljust(15, b" ")
        for part in (1, 2, 3):
            self.cmd(0xB5, 0, part, *raw[(part - 1) * 5: part * 5])

    # ---- groups --------------------------------------------------------------------------
    def _extended(self) -> bool:
        if self.info is None:
            self.read_info()
        return self.info.extended

    def read_group(self, group: str) -> dict[str, float]:
        return {p.key: self.read_param(p.idx) for p in group_params(group, self._extended())}

    def read_all(self) -> dict:
        info = self.read_info()
        return {"motor_id": self.motor_id, "info": info.__dict__ | {"extended": info.extended},
                "params": {g: self.read_group(g) for g in GROUPS},
                "time": time.strftime("%Y-%m-%d %H:%M:%S")}

    def backup(self, tag: str = "auto") -> Path:
        data = self.read_all()
        path = backup_dir() / f"motor{self.motor_id}_{time.strftime('%Y%m%d-%H%M%S')}_{tag}.json"
        path.write_text(json.dumps(data, indent=2, default=str))
        self._backed_up = True
        return path

    def write_group(self, group: str, values: dict[str, float], *, allow_risky: bool = False,
                    only_changed: bool = True, backup: bool = True,
                    progress: Callable[[str], None] | None = None) -> list[str]:
        """Write a parameter group like the vendor tool, then run its save sequence (C2/C1/reboot).

        Returns the list of keys written. Raises before touching the motor if a risky value
        would change without allow_risky.
        """
        params = group_params(group, self._extended())
        current = self.read_group(group) if only_changed else {}
        todo: list[tuple[Param, float]] = []
        for p in params:
            if p.key not in values:
                continue
            v = p.coerce(values[p.key])
            if only_changed and p.key in current and abs(p.coerce(current[p.key]) - v) <= 1e-6 * max(1, abs(v)):
                continue
            if p.risky and not allow_risky:
                raise MotorError(f"'{p.name}' is a risky parameter ({p.note or 'can disable the motor'}); "
                                 f"pass allow_risky to change it")
            todo.append((p, v))
        if not todo:
            return []
        if backup and not self._backed_up:
            path = self.backup("before-write")
            progress and progress(f"backup saved: {path}")
        for p, v in todo:
            progress and progress(f"write {p.name} = {p.display(v)}")
            self.write_param(p.idx, v)
        for step in GROUP_POST[group]:
            progress and progress(f"{step}")
            if step == "C1":
                self.save_flash()
            elif step == "C2":
                self.c2()
            elif step == "REBOOT":
                self.reboot()
                time.sleep(1.0)
        return [p.key for p, _ in todo]

    def restore(self, backup_file: str | Path, groups: list[str] | None = None, *, allow_risky: bool = False,
                progress: Callable[[str], None] | None = None) -> dict[str, list[str]]:
        data = json.loads(Path(backup_file).read_text())
        out = {}
        for g in groups or [g for g in GROUPS if g != "info"]:
            if g in data["params"]:
                out[g] = self.write_group(g, data["params"][g], allow_risky=allow_risky, progress=progress)
        return out

    # ---- calibration / zero / id -----------------------------------------------------------
    def calibration_state(self) -> int:
        """0 = not calibrated / busy, 1 = calibrated, 2 = failed."""
        return self.cmd(0x19, 0)[1]

    def calibrate(self, current_a: float | None = None, timeout_s: int = 15,
                  progress: Callable[[int, str], None] | None = None) -> tuple[bool, float]:
        """Encoder calibration as the vendor does it. The rotor WILL move. Returns (ok, result idx 0x12)."""
        if current_a is None:
            current_a = self.read_param(0x0E)
        if not 0 < current_a <= 20:
            raise MotorError(f"calibration current {current_a} A out of range")
        i = int(round(100 * current_a))
        self.cmd(0x19, 1, 0, 0, i & 0xFF, (i >> 8) & 0xFF, 0, 0)
        progress and progress(0, "calibrating")
        for n in range(timeout_s):
            time.sleep(1.0)
            state = self.calibration_state()
            progress and progress(int(100 * (n + 1) / timeout_s), "calibrating")
            if state:
                result = self.read_param(0x12)
                progress and progress(100, "calibrated" if state == 1 else "calibration failed")
                return state == 1, result
        progress and progress(100, "calibration timeout")
        return False, float("nan")

    def read_zero_offset(self) -> int:
        """0x62 (V4.4): multi-turn encoder zero offset, encoder pulses (int32)."""
        return struct.unpack_from("<i", self.cmd(0x62), 4)[0]

    def _wait_alive(self, timeout_s: float = 4.0) -> None:
        end = time.monotonic() + timeout_s
        while time.monotonic() < end:
            try:
                self.status1()
                return
            except NoReply:
                time.sleep(0.2)
        raise MotorError(f"motor {self.motor_id} did not come back after reboot")

    def _record_zero(self, old: int, new: int, how: str) -> Path:
        backup_dir().mkdir(parents=True, exist_ok=True)
        path = backup_dir() / f"zero-id{self.motor_id}-{time.strftime('%Y%m%d-%H%M%S')}.json"
        path.write_text(json.dumps({"motor_id": self.motor_id, "name": self.info.name if self.info else None,
                                    "old_offset": old, "new_offset": new, "how": how,
                                    "time": time.strftime("%Y-%m-%d %H:%M:%S")}, indent=2))
        return path

    def set_zero_here(self) -> tuple[int, int]:
        """Current position becomes 0 (V4.4 0x64): motor OFF (ROM write only works disabled), 0x64, 0x76 reboot.
        Flash write. The old offset is saved to the backup folder so it can be restored with write_zero_offset."""
        old = self.read_zero_offset()
        self.motor_off()
        time.sleep(0.05)
        new = struct.unpack_from("<i", self.cmd(0x64), 4)[0]
        self._record_zero(old, new, "0x64 set zero here")
        self.reboot()
        time.sleep(1.0)
        self._wait_alive()
        return old, new

    def write_zero_offset(self, offset: int) -> None:
        """0x63: write a given zero offset (pulses) to ROM, then reboot. Used to undo a zero."""
        old = self.read_zero_offset()
        self.motor_off()
        time.sleep(0.05)
        self.cmd(0x63, 0, 0, 0, *struct.pack("<i", int(offset)))
        self._record_zero(old, int(offset), "0x63 write offset")
        self.reboot()
        time.sleep(1.0)
        self._wait_alive()

    def change_id(self, new_id: int, settle_s: float = 3.0) -> None:
        """Vendor frame `20 05 05 00 <id>` (V4.4 doc has DATA[2]=0; firmware echoes the frame).

        The new ID takes effect after reboot (V4.4 doc), so accept the echo from either ID,
        reboot, then confirm the motor answers on the new ID before switching the link.
        """
        if not 1 <= new_id <= 32:
            raise MotorError("motor ID must be 1..32")
        old = self.motor_id
        frame = bytes([0x20, 0x05, 0x05, 0x00]) + struct.pack("<I", new_id)
        try:
            self.link.request(frame, timeout=0.3)
        except NoReply:
            self.link.request(frame, timeout=0.3, reply_id=new_id)
        self.reboot()
        self.link.set_motor_id(new_id)
        deadline = time.monotonic() + settle_s
        while time.monotonic() < deadline:
            time.sleep(0.3)
            try:
                self.cmd(0x9A)
                return
            except NoReply:
                continue
        self.link.set_motor_id(old)
        raise MotorError(f"motor did not come back on ID {new_id}; still using ID {old}. Run a scan.")

    # ---- live data -------------------------------------------------------------------------
    def angle(self) -> float:
        return struct.unpack_from("<i", self.cmd(0x92), 4)[0] / 100.0

    def status1(self) -> Status:
        r = self.cmd(0x9A)
        st = struct.unpack_from("<H", r, 6)[0]
        return Status(temp=struct.unpack_from("b", r, 1)[0], board_temp=struct.unpack_from("b", r, 2)[0],
                      brake_released=bool(r[3]), voltage=struct.unpack_from("<h", r, 4)[0] / 10.0, error_state=st, errors=decode_errors(st))

    def live(self) -> Status:
        s = self.status1()
        s.angle = self.angle()
        s.value_2b = self.read_param(0x2B)
        s.value_2a = self.read_param(0x2A)
        return s

    # ---- motion (vendor scaling) -------------------------------------------------------------
    def _ratio(self) -> float:
        if self.info is None:
            self.read_info()
        return self.info.reduction_ratio or 1.0

    def motor_off(self) -> None:
        self.cmd(0x80, wait=False)

    def stop(self) -> None:
        self.cmd(0x81, wait=False)

    def run_current(self, amps: float) -> None:
        """0xA1: int16 0.01 A in DATA[4..5] (V4.4 doc). Braked motors need brake_release() first."""
        iq = max(-32768, min(32767, int(round(100 * amps))))
        self.cmd(0xA1, 0, 0, 0, *struct.pack("<h", iq), 0, 0, wait=False)

    def brake_release(self) -> None:
        self.cmd(0x77)

    def brake_lock(self) -> None:
        self.cmd(0x78)

    def run_speed(self, rpm: float, max_torque_pct: int = 0) -> None:
        """0xA2. rpm = rotor rpm (vendor scaling, output = rpm / ratio). max_torque_pct: DATA[1], torque current
        limit in % of rated current (V4.4 doc); 0 = no extra limit (motor stall current applies, vendor default)."""
        mt = max(0, min(255, int(max_torque_pct)))
        self.cmd(0xA2, mt, 0, 0, *struct.pack("<i", int(round(600 * rpm / self._ratio()))), wait=False)

    def set_comm_timeout(self, ms: int) -> None:
        """0xB3 (V4.4): if no CAN frame arrives for `ms`, the motor cuts its output (and locks the brake).
        0 = off (factory default). The host must keep sending at least every `ms` while it is on."""
        self.cmd(0xB3, 0, 0, 0, *struct.pack("<I", max(0, int(ms))))

    def position_limits(self) -> tuple[float, float] | None:
        """(lowest, highest) absolute angle the motor accepts for 0xA4/0xA8, from planning 0x1B/0x1A.
        The firmware clamps targets outside this window. None if both are 0 (treated as not set)."""
        hi, lo = self.read_param(0x1A), self.read_param(0x1B)
        return None if not hi and not lo else (-abs(lo), abs(hi))

    def read_9c(self) -> dict:
        """0x9C (V4.4 doc): motor temp 1 °C, iq 0.01 A, output speed 1 dps, output angle 1° (int16)."""
        r = self.cmd(0x9C)
        return {"temp": struct.unpack_from("b", r, 1)[0], "iq": struct.unpack_from("<h", r, 2)[0] / 100,
                "speed_dps": struct.unpack_from("<h", r, 4)[0], "deg": struct.unpack_from("<h", r, 6)[0]}

    def _pos(self, cmd: int, deg: float, rpm: float) -> None:
        spd = max(0, min(0xFFFF, int(round(6 * rpm / self._ratio()))))
        self.cmd(cmd, 0, *struct.pack("<H", spd), *struct.pack("<i", int(round(100 * deg))), wait=False)

    def run_position(self, deg: float, rpm: float) -> None:
        self._pos(0xA4, deg, rpm)

    def run_increment(self, deg: float, rpm: float) -> None:
        self._pos(0xA8, deg, rpm)


def scan(transport: Transport, ids=range(1, 33), timeout: float = 0.03) -> list[int]:
    found = []
    for i in ids:
        try:
            CanLink(transport, i, timeout=timeout, read_retries=0).request(bytes([0x9A]))
            found.append(i)
        except NoReply:
            pass
    return found


__all__ = ["Motor", "MotorInfo", "Status", "CanLink", "Rs485Link", "open_link", "open_transport", "scan",
           "MotorError", "NoReply", "ReadOnlyError", "modbus_crc", "PARAMS", "backup_dir"]
