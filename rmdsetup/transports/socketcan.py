"""Linux SocketCAN transport (any adapter with a kernel driver, or vcan)."""
from __future__ import annotations

import os
import select
import socket
import struct

from .base import CanFrame, Transport, TransportError

_FMT = "=IB3x8s"
_EFF, _RTR, _ERR = 0x80000000, 0x40000000, 0x20000000


def list_interfaces() -> list[str]:
    out = []
    try:
        for name in sorted(os.listdir("/sys/class/net")):
            try:
                with open(f"/sys/class/net/{name}/type") as f:
                    if f.read().strip() == "280":  # ARPHRD_CAN
                        out.append(name)
            except OSError:
                pass
    except OSError:
        pass
    return out


class SocketCanTransport(Transport):
    def __init__(self, iface: str):
        self.name = f"socketcan:{iface}"
        try:
            self.sock = socket.socket(socket.AF_CAN, socket.SOCK_RAW, socket.CAN_RAW)
            self.sock.bind((iface,))
        except OSError as e:
            raise TransportError(f"cannot open {iface}: {e} (is it up? `ip link set {iface} up type can bitrate 1000000`)") from e
        self.sock.setblocking(False)

    def send(self, frame: CanFrame) -> None:
        cid = frame.can_id | (_EFF if frame.extended else 0) | (_RTR if frame.rtr else 0)
        raw = struct.pack(_FMT, cid, len(frame.data), frame.data.ljust(8, b"\0"))
        try:
            select.select([], [self.sock], [], 0.1)
            self.sock.send(raw)
        except OSError as e:
            raise TransportError(f"{self.name}: send failed: {e}") from e

    def recv(self, timeout: float) -> CanFrame | None:
        while True:
            r, _, _ = select.select([self.sock], [], [], max(timeout, 0))
            if not r:
                return None
            try:
                raw = self.sock.recv(16)
            except BlockingIOError:
                if timeout <= 0:
                    return None
                continue
            cid, dlc, data = struct.unpack(_FMT, raw)
            if cid & _ERR:
                continue
            ext = bool(cid & _EFF)
            return CanFrame(cid & (0x1FFFFFFF if ext else 0x7FF), data[: min(dlc, 8)], ext, bool(cid & _RTR))

    def close(self) -> None:
        self.sock.close()
