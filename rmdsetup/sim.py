"""Simulated MyActuator motor speaking the reverse-engineered protocol.

Behaviour follows what the vendor tool expects (see PROTOCOL.md); values are plausible X4-36
defaults, NOT real factory data. Used for tests and for trying the GUI without hardware.
"""
from __future__ import annotations

import math
import queue
import struct
import threading
import time

from .params import BY_IDX, VARIANT_EXTENDED
from .transports.base import CanFrame, Transport

DEFAULTS = {
    0x01: 1001.0, 0x02: 250704.0, 0x03: 36.0,
    0x0B: 0.0, 0x0C: 14.0, 0x0D: 16384.0, 0x0E: 3.0, 0x0F: 0.0, 0x10: 0.0, 0x11: 12345.0, 0x12: 0.0,
    0x08: 0.5, 0x09: 0.0, 0x0A: 0.0, 0x31: 1.0, 0x06: 0.05, 0x07: 0.01, 0x2D: 0.0, 0x30: 1.0,
    0x04: 0.3, 0x05: 0.05, 0x2C: 0.0, 0x2E: 1.0, 0x2F: 1.0,
    0x13: 52.0, 0x14: 16.0, 0x15: 5.0, 0x16: 100.0, 0x17: 5.0, 0x18: 40.0, 0x19: 0.0,
    0x3F: 100.0, 0x40: 100.0, 0x41: 0.0,
    0x1A: 0.0, 0x1B: 0.0, 0x1C: 10000.0, 0x1D: 10000.0, 0x1E: 300.0, 0x1F: 10000.0, 0x20: 10000.0,
    0x21: 0.0, 0x3E: 2.4,
    0x22: 6.1, 0x23: 20.0, 0x24: 10.0, 0x25: 85.0, 0x26: 70.0, 0x27: 3000.0, 0x28: 2000.0,
    0x29: 0.0, 0x32: 0.0, 0x3B: 0.0, 0x3C: 0.0, 0x3D: 0.0,
    0x33: 0.0, 0x34: 0.0, 0x35: 0.0, 0x36: 0.0, 0x37: 0.0, 0x38: 0.0, 0x39: 0.0,
}


class SimMotor:
    def __init__(self, motor_id: int = 1, name: str = "X4-36V4", extended: bool = False,
                 calib_polls: int = 3):
        self.id = motor_id
        self.flash = dict(DEFAULTS)
        self.ram = dict(self.flash)
        self.name = name.ljust(15)[:15]
        self.firmware = 20250704
        self.variant = VARIANT_EXTENDED if extended else 0x10000001
        self.calibrated = True
        self.calib_left = -1
        self.calib_polls = calib_polls
        self.angle = 0.0          # output deg
        self.zero_offset = 0      # 0x62 / 0x63 / 0x64
        self.pending_zero = None
        self.speed_dps = 0.0
        self.target = None        # (mode, value, speed_limit)
        self.errors = 0
        self.voltage = 24.0
        self.temp = 32
        self.board_temp = 35
        self.flash_writes = 0
        self.brake_released = False
        self.pending_id: int | None = None
        self.log: list[bytes] = []
        self._t = time.monotonic()

    # physics -------------------------------------------------------------------------------
    def _step(self) -> None:
        now = time.monotonic()
        dt, self._t = now - self._t, now
        if not self.target:
            self.speed_dps = 0.0
            return
        mode, val, lim = self.target
        if mode == "speed":
            self.speed_dps = val
        elif mode in ("pos", "inc"):
            err = val - self.angle
            v = math.copysign(min(abs(err) / max(dt, 1e-3), lim or 360.0), err)
            self.speed_dps = v
        elif mode == "current":
            self.speed_dps = val * 50.0
        self.angle += self.speed_dps * dt

    # protocol --------------------------------------------------------------------------------
    def handle(self, d: bytes) -> list[tuple[int, bytes]]:
        """Process one 8-byte request; return [(reply_motor_id, 8-byte reply), ...]."""
        self.log.append(bytes(d))
        self._step()
        cmd = d[0]
        rep = bytearray(8)
        rep[0] = cmd
        rid = self.id
        if cmd == 0xC0:
            idx, rw = d[2], d[3]
            rep[2], rep[3] = idx, rw
            if idx == 0x3A:
                rep[4:8] = struct.pack("<I", self.variant)
            elif rw == 1:
                live = {0x2B: self.speed_dps / 6.0, 0x2A: abs(self.speed_dps) * 0.01}
                rep[4:8] = struct.pack("<f", live.get(idx, self.ram.get(idx, 0.0)))
            else:
                if idx not in self.ram:
                    return []
                self.ram[idx] = struct.unpack_from("<f", d, 4)[0]
                rep[4:8] = d[4:8]
        elif cmd == 0xC1:
            self.flash = dict(self.ram)
            self.flash_writes += 1
        elif cmd == 0xC2:
            pass
        elif cmd == 0x19:
            if d[1] == 1:
                self.calib_left = self.calib_polls
                self.calibrated = False
            else:
                if self.calib_left > 0:
                    self.calib_left -= 1
                    rep[1] = 0
                elif self.calib_left == 0:
                    self.calib_left = -1
                    self.calibrated = True
                    self.ram[0x12] = 98.0
                    rep[1] = 1
                else:
                    rep[1] = 1 if self.calibrated else 0
        elif cmd == 0x20:
            fn = d[1]
            if fn == 0x05:
                new_id = struct.unpack_from("<I", d, 4)[0]
                if not 1 <= new_id <= 32:
                    return []
                self.pending_id = new_id
            elif fn == 0x02:
                self.ram[0x32] = float(d[4])
            rep[1:8] = d[1:8]
        elif cmd == 0x62:
            rep[4:8] = struct.pack("<i", self.zero_offset)
        elif cmd == 0x64:                     # sim scale: 100 pulses per output degree
            self.pending_zero = self.zero_offset + int(round(self.angle * 100))
            rep[4:8] = struct.pack("<i", self.pending_zero)
            self.flash_writes += 1
        elif cmd == 0x63:
            self.pending_zero = struct.unpack_from("<i", d, 4)[0]
            rep[:] = d
            self.flash_writes += 1
        elif cmd == 0x76:
            if self.pending_zero is not None:
                self.angle -= (self.pending_zero - self.zero_offset) / 100.0
                self.zero_offset, self.pending_zero = self.pending_zero, None
            if self.pending_id:
                self.id, self.pending_id = self.pending_id, None
            self.ram = dict(self.flash)
            self.target = None
            return []  # rebooting, no reply
        elif cmd in (0x80, 0x81):
            self.target = None
        elif cmd == 0x77:
            self.brake_released = True
        elif cmd == 0x78:
            self.brake_released = False
        elif cmd == 0x92:
            rep[4:8] = struct.pack("<i", int(round(self.angle * 100)))
        elif cmd == 0x9A:
            rep[1] = self.temp & 0xFF
            rep[2] = self.board_temp & 0xFF
            rep[3] = 1 if self.brake_released else 0
            rep[4:6] = struct.pack("<h", int(self.voltage * 10))
            rep[6:8] = struct.pack("<H", self.errors)
        elif cmd == 0x9C:
            rep[1] = self.temp & 0xFF
            rep[4:6] = struct.pack("<h", int(self.speed_dps))
            rep[6:8] = struct.pack("<h", int(self.angle) % 360)
        elif cmd == 0xA1:
            self.target = ("current", struct.unpack_from("<h", d, 4)[0] / 100.0, None)
        elif cmd == 0xA2:
            self.target = ("speed", struct.unpack_from("<i", d, 4)[0] / 100.0, None)
        elif cmd in (0xA4, 0xA8):
            lim = struct.unpack_from("<H", d, 2)[0]
            val = struct.unpack_from("<i", d, 4)[0] / 100.0
            tgt = val if cmd == 0xA4 else self.angle + val
            hi, lo = self.ram.get(0x1A, 0.0), self.ram.get(0x1B, 0.0)
            if hi or lo:                      # like the real motor: clamp to the planning position limits
                tgt = max(-lo, min(hi, tgt))
            self.target = ("pos" if cmd == 0xA4 else "inc", tgt, float(lim))
        elif cmd == 0xB3:                     # communication interruption protection time, ms (V4.4)
            self.comm_timeout_ms = struct.unpack_from("<I", d, 4)[0]
            rep[:] = d
        elif cmd == 0xB2:
            rep[4:8] = struct.pack("<I", self.firmware)
        elif cmd == 0xB5:
            part = d[2]
            if not 1 <= part <= 3:
                return []
            chunk = self.name.encode()[(part - 1) * 5: part * 5]
            if d[1] == 1:
                rep[1], rep[2] = 1, part
                rep[3:8] = chunk
            else:
                name = bytearray(self.name.encode())
                name[(part - 1) * 5: part * 5] = bytes(d[3:8])
                self.name = name.decode(errors="replace")
                rep[1:8] = d[1:8]
        else:
            return []
        return [(rid, bytes(rep))]


class SimTransport(Transport):
    """In-process CAN bus with simulated motors attached."""

    def __init__(self, motors: list[SimMotor] | None = None, latency: float = 0.001):
        self.name = "sim"
        self.motors = motors or [SimMotor(1)]
        self.latency = latency
        self._q: queue.Queue[CanFrame] = queue.Queue()
        self.sent: list[CanFrame] = []

    def send(self, frame: CanFrame) -> None:
        self.sent.append(frame)
        if frame.extended or len(frame.data) != 8:
            return
        for m in self.motors:
            if frame.can_id in (0x140 + m.id, 0x280):
                for rid, rep in m.handle(frame.data):
                    self._q.put(CanFrame(0x240 + rid, rep))

    def recv(self, timeout: float) -> CanFrame | None:
        try:
            return self._q.get(timeout=timeout) if timeout > 0 else self._q.get_nowait()
        except queue.Empty:
            return None


def run_socketcan_sim(iface: str, ids: list[int], extended: bool = False, verbose: bool = False) -> None:
    """Attach simulated motors to a SocketCAN interface (e.g. vcan0) until Ctrl-C."""
    from .transports.socketcan import SocketCanTransport
    bus = SocketCanTransport(iface)
    motors = [SimMotor(i, extended=extended) for i in ids]
    stop = threading.Event()
    print(f"simulating motors {ids} on {iface} (Ctrl-C to stop)", flush=True)
    try:
        while not stop.is_set():
            f = bus.recv(0.5)
            if f is None or f.extended or len(f.data) != 8:
                continue
            for m in motors:
                if f.can_id in (0x140 + m.id, 0x280):
                    for rid, rep in m.handle(f.data):
                        bus.send(CanFrame(0x240 + rid, rep))
                        if verbose:
                            print(f"{f}  ->  {0x240 + rid:03X} {rep.hex(' ')}", flush=True)
    except KeyboardInterrupt:
        pass
    finally:
        bus.close()


__all__ = ["SimMotor", "SimTransport", "run_socketcan_sim", "BY_IDX"]
