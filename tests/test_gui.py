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
    assert wait_until(app, lambda: w.st["voltage"].text() == "24.000"), errors
    w._run()
    w._motor_off()
    w.live.setChecked(False)

    # calibration
    w._calibrate()
    assert wait_until(app, lambda: "calibrated" == w.calib_label.text(), timeout=15), errors
    w._disconnect()
    assert w.motor is None
    assert not errors, errors
    w.close()
