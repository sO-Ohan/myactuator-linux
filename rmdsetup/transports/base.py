"""Common CAN frame type and transport interface."""
from __future__ import annotations

import abc
from dataclasses import dataclass, field
import time


@dataclass
class CanFrame:
    can_id: int
    data: bytes = b""
    extended: bool = False
    rtr: bool = False
    timestamp: float = field(default_factory=time.monotonic)

    def __post_init__(self) -> None:
        self.data = bytes(self.data)
        if len(self.data) > 8:
            raise ValueError("classic CAN payload is max 8 bytes")

    def __str__(self) -> str:
        cid = f"{self.can_id:08X}" if self.extended else f"{self.can_id:03X}"
        return f"{cid} [{len(self.data)}] {self.data.hex(' ').upper()}"


class TransportError(Exception):
    pass


class Transport(abc.ABC):
    """Raw CAN frame transport. Implementations must be thread-safe for send/recv from different threads."""

    name = "transport"

    @abc.abstractmethod
    def send(self, frame: CanFrame) -> None: ...

    @abc.abstractmethod
    def recv(self, timeout: float) -> CanFrame | None:
        """Return the next received frame, or None after `timeout` seconds."""

    def drain(self) -> int:
        n = 0
        while self.recv(0) is not None:
            n += 1
        return n

    def close(self) -> None:  # noqa: B027 - optional
        pass

    def __enter__(self):
        return self

    def __exit__(self, *exc) -> None:
        self.close()
