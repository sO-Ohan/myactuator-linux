import json
import os
import queue
import struct
import subprocess
import sys
import time

import pytest

from rmdsetup.params import BY_IDX, BY_KEY, GROUP_ORDER, PARAMS, decode_errors
from rmdsetup.protocol import CanLink, Motor, MotorError, NoReply, modbus_crc, scan
from rmdsetup.sim import SimMotor, SimTransport
from rmdsetup.transports.base import CanFrame


@pytest.fixture(autouse=True)
def _tmp_backups(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path))


def make(ids=(1,), **kw):
    t = SimTransport([SimMotor(i, **kw) for i in ids])
    return t, Motor(CanLink(t, ids[0]))


def test_param_table_consistent():
    idxs = [p.idx for p in PARAMS]
    assert len(idxs) == len(set(idxs))
    for g, order in GROUP_ORDER.items():
        assert all(BY_KEY[k].group == g for k in (p.key for p in PARAMS if p.idx in order))


def test_modbus_crc_vendor_example():
    f = bytes([0x3E, 0x01, 0x08, 0x9A] + [0] * 7)
    c = modbus_crc(f)
    assert bytes([c & 0xFF, c >> 8]) == bytes.fromhex("721a")


def test_info_and_groups():
    t, m = make()
    info = m.read_info()
    assert info.name == "X4-36V4" and info.firmware == 20250704 and info.reduction_ratio == 36
    assert info.calibrated is None and not info.extended
    assert not any(f.data[0] == 0x19 for f in t.sent)  # connect sends no vendor-private 0x19
    pid = m.read_group("pid")
    assert pid["cur_kp"] == pytest.approx(0.3)
    assert "outencoder" not in m.read_group("encoder")
    t2, m2 = make(extended=True)
    assert "outencoder" in m2.read_group("encoder")


def test_write_only_changed_and_vendor_sequence():
    t, m = make()
    sim = t.motors[0]
    written = m.write_group("pid", {"cur_kp": 0.3, "spd_kp": 0.07})
    assert written == ["spd_kp"]
    cmds = [f.data[0] for f in t.sent]
    assert cmds[-2:] == [0xC2, 0xC1]  # vendor PID save sequence
    assert sim.flash[0x06] == pytest.approx(0.07)
    assert sim.flash_writes == 1
    assert list((os.environ["XDG_DATA_HOME"] + "/rmdsetup/backups") and
                os.listdir(os.environ["XDG_DATA_HOME"] + "/rmdsetup/backups"))


def test_risky_params_guarded():
    t, m = make()
    with pytest.raises(MotorError):
        m.write_group("encoder", {"pole_pairs": 7})
    assert t.motors[0].flash[0x0C] == 14
    with pytest.raises(MotorError):
        m.write_param(0x0C, 999)  # out of safe range


def test_can_filter_uses_function_control():
    t, m = make()
    m.write_group("motor", {"can_filter": 1})
    assert any(f.data[:2] == b"\x20\x02" and f.data[4] == 1 for f in t.sent)


def test_calibration_flow():
    t, m = make()
    steps = []
    ok, res = m.calibrate(3.0, timeout_s=10, progress=lambda p, s: steps.append(s))
    assert ok and res == pytest.approx(98.0)
    start = next(f.data for f in t.sent if f.data[0] == 0x19 and f.data[1] == 1)
    assert start == bytes([0x19, 1, 0, 0, 0x2C, 0x01, 0, 0])  # 300 = 3.00 A * 100


def test_change_id_and_scan():
    t, m = make(ids=(1, 2))
    assert scan(t) == [1, 2]
    t.motors[1].id = 9  # free the target
    m.change_id(5)
    assert m.motor_id == 5 and scan(t) == [5, 9]
    sent = next(f for f in t.sent if f.data[0] == 0x20)
    assert sent.can_id == 0x141 and sent.data == bytes([0x20, 5, 5, 0, 5, 0, 0, 0])


def test_motion_scaling():
    t, m = make()
    m.read_info()
    m.run_speed(360)              # 600*360/36 = 6000
    assert struct.unpack_from("<i", t.sent[-1].data, 4)[0] == 6000
    m.run_position(90, 60)        # speed 6*60/36 = 10, pos 9000
    d = t.sent[-1].data
    assert d[0] == 0xA4 and struct.unpack_from("<H", d, 2)[0] == 10 and struct.unpack_from("<i", d, 4)[0] == 9000


def test_current_mode_and_brake():
    t, m = make()
    m.run_current(-1.5)
    assert t.sent[-1].data == bytes([0xA1, 0, 0, 0]) + struct.pack("<h", -150) + b"\0\0"
    m.brake_release()
    assert m.status1().brake_released is True
    m.brake_lock()
    assert m.status1().brake_released is False


def test_status_and_errors():
    t, m = make()
    t.motors[0].errors = 0x1008
    s = m.live()
    assert s.voltage == 24.0 and s.temp == 32
    assert s.errors == ["over-voltage", "motor over-temperature"]
    assert decode_errors(0x8000) == ["unknown bits 0x8000"]


def test_no_reply():
    t, m = make()
    m.link.motor_id = 7
    with pytest.raises(NoReply):
        m.read_param(0x0C)


def test_restore_roundtrip(tmp_path):
    t, m = make()
    path = m.backup("test")
    m.write_group("protection", {"over_voltage": 40})
    assert t.motors[0].flash[0x13] == 40
    m.restore(path, ["protection"])
    assert t.motors[0].flash[0x13] == 52
    assert json.loads(path.read_text())["params"]["pid"]["cur_kp"] == pytest.approx(0.3)


# ---------------------------------------------------------------- USBCAN-Z driver vs fake device
class _Timeout(Exception):
    pass


class FakeEp:
    def __init__(self, addr, dev):
        self.bEndpointAddress = addr
        self.dev = dev
        self.q = queue.Queue()

    def read(self, size, timeout):
        try:
            return self.q.get(timeout=timeout / 1000)
        except queue.Empty:
            raise self.dev.usb.core.USBTimeoutError("timeout") from None

    def write(self, data, timeout):
        self.dev.on_write(self.bEndpointAddress, bytes(data))
        return len(data)


class FakeZlg:
    """Implements the USB protocol as reverse-engineered, with a SimMotor on the bus."""

    def __init__(self, usb):
        self.usb = usb
        self.bus = 0
        self.address = 1
        self.eps = [FakeEp(0x81, self), FakeEp(0x01, self), FakeEp(0x82, self), FakeEp(0x02, self)]
        self.motor = SimMotor(1)
        self.cmds = []
        self.started = False
        self.bInterfaceNumber = 0

    # pyusb-ish API
    def is_kernel_driver_active(self, i):
        return False

    def set_configuration(self):
        pass

    def get_active_configuration(self):
        return {(0, 0): self}

    def endpoints(self):
        return self.eps

    def on_write(self, ep, data):
        from rmdsetup.transports.usbcanz import REC, pack_record, unpack_record
        if ep == 0x01:
            self.cmds.append(data)
            rep = bytearray(16)
            rep[0], rep[1], rep[2] = 0x12, data[1], 0x81
            if data[1] == 0x14:
                rep[2] = 0x80 | 5
                rep[4:8] = b"Z123"
            if data[1] == 0x0E:
                self.started = True
            self.eps[0].q.put(bytes(rep))
        elif ep == 0x02:
            assert self.started, "frame sent before StartCAN"
            for i in range(0, len(data), REC):
                _, _, f = unpack_record(data[i:i + REC])
                if f.can_id == 0x140 + self.motor.id:
                    for rid, rep in self.motor.handle(f.data):
                        self.eps[2].q.put(pack_record(CanFrame(0x240 + rid, rep)))
            self.eps[0].q.put(bytes([0x13, 0, 1]) + bytes(13))


def test_usbcanz_record_roundtrip():
    from rmdsetup.transports.usbcanz import pack_record, unpack_record
    for f in (CanFrame(0x141, bytes(range(8))), CanFrame(0x1ABCDE01, b"\x01\x02", extended=True)):
        rtype, ch, g = unpack_record(pack_record(f))
        assert (rtype, ch, g.can_id, g.data, g.extended) == (0, 0, f.can_id, f.data, f.extended)
    r = pack_record(CanFrame(0x141, b"\x9a" + bytes(7)))
    assert r[6] == 0x08 and r[7:11] == struct.pack("<I", 0x141 << 5)


def test_usbcanz_driver_with_fake_device(monkeypatch):
    import usb.core
    import usb.util
    fake = FakeZlg(usb)
    monkeypatch.setattr(usb.core, "find", lambda **kw: iter([fake]))
    monkeypatch.setattr(usb.util, "claim_interface", lambda *a: None)
    monkeypatch.setattr(usb.util, "release_interface", lambda *a: None)
    monkeypatch.setattr(usb.util, "dispose_resources", lambda *a: None)
    from rmdsetup.transports.usbcanz import UsbCanZTransport
    t = UsbCanZTransport()
    try:
        assert t.info["serial"] == "Z123"
        init = [c for c in fake.cmds if c[1] in (3, 4, 0x0E)]
        assert init[0] == bytes([0x12, 3, 4, 0, 0, 0x00, 0x14])          # 1 Mbit/s
        assert init[1] == bytes.fromhex("12040a0040") + bytes(4) + b"\xff" * 4
        assert init[2] == bytes([0x12, 0x0E, 2, 0, 0])
        m = Motor(CanLink(t, 1))
        assert m.read_info().name == "X4-36V4"
    finally:
        t.close()
    assert fake.cmds[-1][:2] == bytes([0x12, 0x0F])


# ---------------------------------------------------------------- real SocketCAN (vcan0) end to end
def _vcan_up():
    try:
        with open("/sys/class/net/vcan0/operstate") as f:
            return f.read().strip() in ("up", "unknown")
    except OSError:
        return False


@pytest.mark.skipif(not _vcan_up(), reason="vcan0 not available")
def test_cli_against_sim_on_vcan0():
    sim = subprocess.Popen([sys.executable, "-m", "rmdsetup.cli", "sim", "vcan0", "--ids", "3"])
    try:
        time.sleep(0.8)
        run = lambda *a: subprocess.run([sys.executable, "-m", "rmdsetup.cli", "-i", "socketcan:vcan0", *a],
                                        capture_output=True, text=True, timeout=30)
        out = run("scan")
        assert "3" in out.stdout, out.stderr
        out = run("--id", "3", "info")
        assert "X4-36V4" in out.stdout and out.returncode == 0, out.stderr
        out = run("--id", "3", "get", "pole_pairs")
        assert "= 14" in out.stdout
        out = run("--id", "3", "set", "over_voltage=50")
        assert "written: over_voltage" in out.stdout, out.stdout + out.stderr
    finally:
        sim.terminate()
        sim.wait(5)


def test_read_only_guard():
    from rmdsetup.protocol import ReadOnlyError, _is_read
    t, m = make()
    m.link.read_only = True
    m.read_info(); m.read_all(); m.live()                    # everything the GUI does on connect + live view
    n = len(t.sent)
    for fn in (lambda: m.write_param(0x13, 40), m.save_flash, m.c2, m.reboot, m.calibrate, m.set_zero_here,
               lambda: m.change_id(5), lambda: m.run_speed(10), lambda: m.run_current(0.1), m.brake_release,
               lambda: m.write_name("x"), lambda: m.cmd(0x19, 1), lambda: m.cmd(0xC0, 0, 0x13, 1, 1)):
        with pytest.raises(ReadOnlyError):
            fn()
    assert all(_is_read(f.data) or f.data[0] in (0x80, 0x81) for f in t.sent[n:])  # only reads / off reached the bus
    n = len(t.sent)
    m.motor_off(); m.stop()                                  # safety commands always pass
    assert [f.data[0] for f in t.sent[n:]] == [0x80, 0x81]
    assert not _is_read(bytes([0x9A, 1])) and _is_read(bytes([0xC0, 0, 0x0C, 1]))


# ---------------------------------------------------------------- byte-exact vs real vendor captures (PCAN-View)
def _trc_frames(name, can_id):
    out = []
    for line in open(os.path.join(os.path.dirname(__file__), "data", name)):
        p = line.split()
        if len(p) >= 13 and p[0].endswith(")") and int(p[3], 16) == can_id:
            out.append(bytes.fromhex("".join(p[5:13])))
    return out


def test_pid_save_matches_vendor_capture():
    tx = _trc_frames("PID.trc", 0x143)
    vals = {BY_IDX[f[2]].key: struct.unpack_from("<f", f, 4)[0] for f in tx if f[0] == 0xC0}
    t, m = make(ids=(3,))
    m.write_group("pid", vals, only_changed=False, backup=False)
    from rmdsetup.protocol import _is_read
    assert [f.data for f in t.sent if not _is_read(f.data)] == tx
    # every write reply in the capture is an exact echo, which is what CanLink matches on
    rx = _trc_frames("PID.trc", 0x243)
    assert rx == tx


def test_info_save_capture_format():
    tx = _trc_frames("MI.trc", 0x143)
    assert [f[0] for f in tx] == [0xC0, 0xB5, 0xB5, 0xB5, 0xC0, 0xC0, 0xC1]
    assert struct.unpack_from("<f", tx[5], 4)[0] == 36.0 and tx[5][2] == 0x03   # reduction ratio
    assert [f[1:3] for f in tx[1:4]] == [b"\x00\x01", b"\x00\x02", b"\x00\x03"]  # B5 00 part = name write


def test_comm_timeout_and_position_limits():
    t, m = make()
    m.set_comm_timeout(500)
    assert t.sent[-1].data == bytes([0xB3, 0, 0, 0]) + struct.pack("<I", 500)
    assert t.motors[0].comm_timeout_ms == 500
    assert m.position_limits() is None                      # sim default 0/0 = not set
    m.write_param(0x1A, 180); m.write_param(0x1B, 180)
    assert m.position_limits() == (-180.0, 180.0)
    m.read_info()
    m.run_position(431, 360)                                # sim clamps like the real motor
    assert t.motors[0].target[1] == 180.0


def test_zero_set_and_undo(tmp_path):
    t, m = make()
    m.read_info()
    sim = t.motors[0]
    sim.angle = 42.0
    assert m.read_zero_offset() == 0
    old, new = m.set_zero_here()
    sent = [f.data[0] for f in t.sent]
    i = sent.index(0x64)
    assert old == 0 and new == 4200 and 0x80 in sent[:i] and 0x76 in sent[i:]   # off before ROM write, reboot after
    assert abs(m.angle()) < 0.01 and m.read_zero_offset() == 4200
    rec = sorted((tmp_path / "rmdsetup" / "backups").glob("zero-id1-*.json"))
    assert rec and json.loads(rec[-1].read_text())["old_offset"] == 0
    m.write_zero_offset(old)                                                      # undo
    assert abs(m.angle() - 42.0) < 0.01 and m.read_zero_offset() == 0
    m.link.read_only = True
    assert m.read_zero_offset() == 0                                              # 0x62 is a read
