"""Userspace (libusb) driver for the MyActuator USBCAN-Z = ZLG USBCAN-I protocol (USB 0471:1200).

Reverse-engineered from ZLG usbcan.dll / usbcan.sys; see myactuator-re/notes/USBCAN_Z.md.
Endpoints of interface 0 in descriptor order:
  0 IN  status / command replies (16-byte messages)
  1 OUT commands  `12 <cmd> <len> 00 ...`
  2 IN  received CAN frames, 19-byte records
  3 OUT CAN frames to send, 19-byte records
"""
from __future__ import annotations

import logging
import queue
import struct
import threading
import time

from .base import CanFrame, Transport, TransportError

log = logging.getLogger(__name__)

VID, PID = 0x0471, 0x1200
REC = 19
TIMING = {  # SJA1000 BTR0/BTR1 @16 MHz, ZLG table
    1_000_000: (0x00, 0x14), 800_000: (0x00, 0x16), 500_000: (0x00, 0x1C), 250_000: (0x01, 0x1C),
    125_000: (0x03, 0x1C), 100_000: (0x04, 0x1C), 50_000: (0x09, 0x1C), 20_000: (0x18, 0x1C),
    10_000: (0x31, 0x1C),
}
STATUS_RECORDS = {0xE1: "error warning", 0xEF: "error warning", 0xE2: "error passive",
                  0xE3: "arbitration lost", 0xE4: "bus error", 0xE5: "bus off"}


def pack_record(frame: CanFrame, channel: int = 0, send_type: int = 0) -> bytes:
    rec = bytearray(REC)
    rec[5] = send_type & 0xFF
    rec[6] = (0x80 if frame.extended else 0) | (0x40 if frame.rtr else 0) | ((channel & 3) << 4) | (len(frame.data) & 0x0F)
    raw_id = (frame.can_id << 3) if frame.extended else (frame.can_id << 5)
    rec[7:11] = struct.pack("<I", raw_id & 0xFFFFFFFF)
    rec[11:11 + len(frame.data)] = frame.data
    return bytes(rec)


def unpack_record(rec: bytes) -> tuple[int, int, CanFrame]:
    """Return (record_type, channel, frame). record_type 0 = data frame."""
    info = rec[6]
    ext = bool(info & 0x80)
    raw_id = struct.unpack_from("<I", rec, 7)[0]
    cid = (raw_id >> 3) & 0x1FFFFFFF if ext else (raw_id >> 5) & 0x7FF
    dlc = min(info & 0x0F, 8)
    frame = CanFrame(cid, bytes(rec[11:11 + dlc]), ext, bool(info & 0x40))
    frame.hw_timestamp = struct.unpack_from("<I", rec, 0)[0]  # type: ignore[attr-defined]
    return rec[4], (info >> 4) & 1, frame


def cmd_init1(channel: int, timing0: int, timing1: int, mode: int = 0) -> bytes:
    return bytes([0x12, 0x03, 0x04, 0x00, ((mode * 8 + channel) << 4) & 0xFF, timing0, timing1])


def cmd_init2(channel: int, acc_code: int = 0, acc_mask: int = 0xFFFFFFFF, filt: int = 1) -> bytes:
    return bytes([0x12, 0x04, 0x0A, 0x00, ((filt * 4 + channel) << 4) & 0xFF]) + \
        struct.pack(">I", acc_code) + struct.pack(">I", acc_mask)


def cmd_start(channel: int) -> bytes:
    return bytes([0x12, 0x0E, 0x02, 0x00, (channel << 4) & 0xFF])


def cmd_reset(channel: int) -> bytes:
    return bytes([0x12, 0x0F, 0x12, 0x00, (channel << 4) & 0xFF])


def list_devices() -> list[str]:
    try:
        import usb.core
    except ImportError:
        return []
    try:
        return [f"bus {d.bus} addr {d.address}" for d in usb.core.find(find_all=True, idVendor=VID, idProduct=PID)]
    except Exception:  # noqa: BLE001 - no backend / permissions
        return []


class UsbCanZTransport(Transport):
    def __init__(self, index: int = 0, bitrate: int = 1_000_000, channel: int = 0,
                 listen_only: bool = False, strict: bool = True):
        try:
            import usb.core
            import usb.util
        except ImportError as e:
            raise TransportError("pyusb is not installed (pacman -S python-pyusb)") from e
        self._usb = usb
        devs = list(usb.core.find(find_all=True, idVendor=VID, idProduct=PID))
        if len(devs) <= index:
            raise TransportError(f"USBCAN-Z ({VID:04x}:{PID:04x}) #{index} not found ({len(devs)} present)")
        self.dev = devs[index]
        self.channel = channel
        self.name = f"usbcanz:{index}"
        if bitrate not in TIMING:
            raise TransportError(f"unsupported bitrate {bitrate}; choose from {sorted(TIMING)}")
        try:
            try:
                if self.dev.is_kernel_driver_active(0):
                    self.dev.detach_kernel_driver(0)
            except (NotImplementedError, usb.core.USBError):
                pass
            try:
                self.dev.set_configuration()
            except usb.core.USBError as e:
                if getattr(e, "errno", None) != 16:  # busy = already configured
                    raise
            intf = self.dev.get_active_configuration()[(0, 0)]
            usb.util.claim_interface(self.dev, intf.bInterfaceNumber)
        except usb.core.USBError as e:
            raise TransportError(f"cannot open USBCAN-Z: {e}. Install the udev rule (packaging/99-usbcan-z.rules) "
                                 f"or run once as root to test.") from e
        self.intf = intf
        self._map_endpoints(list(intf.endpoints()))

        self._rx: queue.Queue[CanFrame] = queue.Queue(maxsize=100_000)
        self._replies: dict[int, bytes] = {}
        self._reply_cv = threading.Condition()
        self._tx_lock = threading.Lock()
        self._stop = threading.Event()
        self.bus_events: list[tuple[float, str]] = []
        self.rx_dropped = 0
        self._threads = [threading.Thread(target=self._status_loop, name="usbcanz-status", daemon=True),
                         threading.Thread(target=self._data_loop, name="usbcanz-data", daemon=True)]
        for t in self._threads:
            t.start()
        try:
            self.info = self.board_info()
        except TransportError:
            self.info = {}
        t0, t1 = TIMING[bitrate]
        ok = (self._command(cmd_init1(channel, t0, t1, 1 if listen_only else 0), 0x03)
              and self._command(cmd_init2(channel), 0x04)
              and self._command(cmd_start(channel), 0x0E))
        if not ok:
            msg = "USBCAN-Z did not acknowledge init/start (protocol not verified on this unit yet)"
            if strict:
                self.close()
                raise TransportError(msg)
            log.warning(msg)

    # -- endpoints -----------------------------------------------------------------------
    def _map_endpoints(self, eps) -> None:
        def is_in(ep):
            return bool(ep.bEndpointAddress & 0x80)
        if len(eps) >= 4 and [is_in(e) for e in eps[:4]] == [True, False, True, False]:
            self.ep_status, self.ep_cmd, self.ep_data_in, self.ep_data_out = eps[:4]
        else:  # fallback: first IN/OUT = status/cmd, second IN/OUT = data
            ins = [e for e in eps if is_in(e)]
            outs = [e for e in eps if not is_in(e)]
            if len(ins) < 2 or len(outs) < 2:
                raise TransportError(f"unexpected endpoint layout: {[hex(e.bEndpointAddress) for e in eps]}")
            self.ep_status, self.ep_data_in = ins[:2]
            self.ep_cmd, self.ep_data_out = outs[:2]
        log.debug("endpoints status=%#x cmd=%#x din=%#x dout=%#x", self.ep_status.bEndpointAddress,
                  self.ep_cmd.bEndpointAddress, self.ep_data_in.bEndpointAddress, self.ep_data_out.bEndpointAddress)

    # -- background readers ----------------------------------------------------------------
    def _status_loop(self) -> None:
        usb = self._usb
        while not self._stop.is_set():
            try:
                buf = bytes(self.ep_status.read(64, timeout=200))
            except usb.core.USBTimeoutError:
                continue
            except usb.core.USBError as e:
                if self._stop.is_set():
                    return
                log.debug("status read: %s", e)
                time.sleep(0.05)
                continue
            for i in range(0, len(buf) - 15, 16):
                msg = buf[i:i + 16]
                if msg[0] == 0x13:
                    continue  # TX acknowledgement
                if msg[2] >= 0x80:
                    with self._reply_cv:
                        self._replies[msg[1]] = msg
                        self._reply_cv.notify_all()

    def _data_loop(self) -> None:
        usb = self._usb
        while not self._stop.is_set():
            try:
                buf = bytes(self.ep_data_in.read(64 * REC, timeout=200))
            except usb.core.USBTimeoutError:
                continue
            except usb.core.USBError as e:
                if self._stop.is_set():
                    return
                log.debug("data read: %s", e)
                time.sleep(0.05)
                continue
            for i in range(0, len(buf) - REC + 1, REC):
                rtype, ch, frame = unpack_record(buf[i:i + REC])
                if rtype == 0:
                    if ch == self.channel:
                        try:
                            self._rx.put_nowait(frame)
                        except queue.Full:
                            self.rx_dropped += 1
                else:
                    self.bus_events.append((time.monotonic(), STATUS_RECORDS.get(rtype, f"status 0x{rtype:02X}")))
                    del self.bus_events[:-100]

    # -- commands ------------------------------------------------------------------------
    def _command(self, data: bytes, reply_cmd: int, timeout: float = 1.0) -> bytes | None:
        with self._reply_cv:
            self._replies.pop(reply_cmd, None)
        self.ep_cmd.write(data, timeout=1000)
        deadline = time.monotonic() + timeout
        with self._reply_cv:
            while reply_cmd not in self._replies:
                left = deadline - time.monotonic()
                if left <= 0:
                    return None
                self._reply_cv.wait(left)
            return self._replies.pop(reply_cmd)

    def board_info(self) -> dict:
        def q(cmd: int) -> bytes:
            r = self._command(bytes([0x12, cmd, 0x01, 0x00]), cmd)
            if r is None:
                raise TransportError(f"no reply to board-info cmd 0x{cmd:02X}")
            return r
        hw = q(0x01)
        fw = q(0x12)
        ser = q(0x14)
        n = (ser[2] & 0x0F) - 1
        typ = q(0x15)
        m = (typ[2] & 0x0F) - 1
        return {"hw_version": struct.unpack_from("<H", hw, 4)[0], "fw_version": struct.unpack_from("<H", fw, 4)[0],
                "serial": ser[4:4 + max(n, 0)].decode(errors="replace"),
                "hw_type": typ[4:4 + max(m, 0)].decode(errors="replace")}

    # -- Transport API ---------------------------------------------------------------------
    def send(self, frame: CanFrame) -> None:
        with self._tx_lock:
            try:
                self.ep_data_out.write(pack_record(frame, self.channel), timeout=1000)
            except self._usb.core.USBError as e:
                raise TransportError(f"USBCAN-Z send failed: {e}") from e

    def recv(self, timeout: float) -> CanFrame | None:
        try:
            if timeout <= 0:
                return self._rx.get_nowait()
            return self._rx.get(timeout=timeout)
        except queue.Empty:
            return None

    def close(self) -> None:
        if self._stop.is_set():
            return
        try:
            self._command(cmd_reset(self.channel), 0x0F, timeout=0.5)
        except Exception:  # noqa: BLE001
            pass
        self._stop.set()
        for t in self._threads:
            t.join(timeout=1)
        try:
            self._usb.util.release_interface(self.dev, self.intf.bInterfaceNumber)
            self._usb.util.dispose_resources(self.dev)
        except Exception:  # noqa: BLE001
            pass
