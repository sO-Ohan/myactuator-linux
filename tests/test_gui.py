"""Offscreen GUI smoke test against the in-process simulator."""
import os
import time

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6")

from PySide6.QtWidgets import QApplication, QMessageBox  # noqa: E402

from rmdsetup.gui.app import MainWindow  # noqa: E402


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


def wait_until(app, cond, timeout=10.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        app.processEvents()
        if cond():
            return True
        time.sleep(0.01)
    return False


def test_gui_session(app, monkeypatch, tmp_path):
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path))
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.StandardButton.Yes)
    monkeypatch.setattr(QMessageBox, "warning", lambda *a, **k: QMessageBox.StandardButton.Yes)
    errors = []
    w = MainWindow(sim=True)
    monkeypatch.setattr(w, "error", lambda m: errors.append(m))
    w.show()
    assert w.iface.currentText() == "sim"
    assert w.mode_label.text() == "READ-ONLY"
    w._toggle_connect()
    assert wait_until(app, lambda: w.motor is not None), errors
    assert w.motor.link.read_only
    assert not w.btn_run.isEnabled() and w.btn_off.isEnabled()   # motion locked, MOTOR OFF available

    # read-only: a save is refused before anything is sent
    w.forms["protection"].edits["over_voltage"].setText("47")
    w._save_group("protection")
    assert wait_until(app, lambda: any("read-only" in e for e in errors)), errors
    errors.clear()
    w.allow_writes.setChecked(True)
    assert not w.motor.link.read_only and w.mode_label.text() == "WRITES ENABLED"
    assert w.info_labels["name"].text() == "X4-36V4"
    assert wait_until(app, lambda: w.forms["protection"].read_values), errors
    assert w.forms["protection"].edits["over_voltage"].text() == "52"
    sim = w.motor.link.transport.motors[0]

    # edit + save a normal param
    w.forms["protection"].edits["over_voltage"].setText("48")
    w._save_group("protection")
    assert wait_until(app, lambda: sim.flash[0x13] == 48), errors
    assert list((tmp_path / "rmdsetup" / "backups").glob("*.json"))

    # risky param is locked in the UI and refused by the library
    assert not w.forms["encoder"].edits["pole_pairs"].isEnabled()

    # PID table
    w.forms["pid"].item(*w.forms["pid"].cells["spd_kp"]).setText("0.08")
    w._save_group("pid")
    assert wait_until(app, lambda: abs(sim.flash[0x06] - 0.08) < 1e-6), errors

    # live data
    w.live.setChecked(True)
    assert wait_until(app, lambda: w.last_status is not None and w.last_status.voltage == 24.0), errors
    assert w.btn_run.isEnabled()
    import struct
    tr = w.motor.link.transport
    w._run()                                   # default: speed 10 rpm out = 6000 x 0.01 dps, torque 30 %
    assert wait_until(app, lambda: any(f.data[:2] == bytes([0xA2, 30]) and
                                       struct.unpack_from("<i", f.data, 4)[0] == 6000 for f in tr.sent)), errors
    assert w.preview.text().split()[2:10] == [b for b in bytes([0xA2, 30, 0, 0]).hex(" ").split()] + \
        struct.pack("<i", 6000).hex(" ").split()     # preview shows exactly what was sent
    w.lim_rpm.setValue(5)
    n = len(tr.sent)
    w._run()                                   # 10 rpm > 5 rpm limit: refused, nothing sent
    assert errors and "safety limit" in errors[-1]
    errors.clear()
    app.processEvents()
    assert not any(f.data[0] == 0xA2 for f in tr.sent[n:])
    w.lim_rpm.setValue(30)

    # motor watchdog 0xB3 was armed when writes were allowed
    assert wait_until(app, lambda: getattr(sim, "comm_timeout_ms", None) == 500), errors

    # travel limit: the motor clamps at +-180, so the GUI refuses 431 deg and sends no A4
    w.forms["planning"].read_values.update(max_pos_angle=180.0, min_neg_angle=180.0)
    w.mode_group.button(1).setChecked(True)
    w.sp_pos.setValue(431)
    n = len(tr.sent)
    w._run()
    assert errors and "travel limit" in errors[-1]
    errors.clear()
    app.processEvents()
    assert not any(f.data[0] == 0xA4 for f in tr.sent[n:])
    w.sp_pos.setValue(90)
    w._run()
    assert wait_until(app, lambda: any(f.data[0] == 0xA4 for f in tr.sent[n:])), errors

    # fail-safe: a fault flag while armed and moved -> MOTOR OFF + banner
    sim.errors = 0x0002
    n = len(tr.sent)
    assert wait_until(app, lambda: w.banner.isVisible()), errors
    assert wait_until(app, lambda: any(f.data[0] == 0x80 for f in tr.sent[n:])), errors
    assert "motor stall" in w.banner.text()
    sim.errors = 0
    w._motor_off()
    w.live.setChecked(False)

    # zero: set here, then undo
    sim.angle = 30.0
    w._set_zero()
    assert wait_until(app, lambda: "is now 0" in w.zero_lbl.text(), timeout=8), errors
    assert sim.zero_offset == 3000
    import PySide6.QtWidgets as QW
    monkeypatch.setattr(QW.QInputDialog, "getInt", lambda *a, **k: (a[3], True))   # accept pre-filled old offset
    w._restore_zero()
    assert wait_until(app, lambda: sim.zero_offset == 0, timeout=8), errors

    # unticking writes: watchdog back to 0, read-only again
    w.allow_writes.setChecked(False)
    assert wait_until(app, lambda: sim.comm_timeout_ms == 0 and w.motor.link.read_only), errors
    w.allow_writes.setChecked(True)

    # calibration
    w._calibrate()
    assert wait_until(app, lambda: "calibrated" == w.calib_label.text(), timeout=15), errors
    w._disconnect()
    assert w.motor is None
    assert not errors, errors
    w.close()
