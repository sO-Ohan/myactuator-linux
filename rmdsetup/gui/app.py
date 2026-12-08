"""rmdsetup-gui: native PySide6 replacement for MYACTUATOR Setup Software."""
from __future__ import annotations

import glob
import json
import sys
import time
import traceback
from collections import deque
from pathlib import Path

from PySide6.QtCore import QObject, QRunnable, Qt, QThreadPool, QTimer, Signal
from PySide6.QtGui import QAction, QColor, QFont
from PySide6.QtWidgets import (QApplication, QCheckBox, QComboBox, QDoubleSpinBox, QFileDialog, QFormLayout,
                               QGridLayout, QGroupBox, QHBoxLayout, QLabel, QLineEdit, QMainWindow,
                               QMessageBox, QPlainTextEdit, QProgressBar, QPushButton, QScrollArea,
                               QSpinBox, QTableWidget, QTableWidgetItem, QTabWidget, QVBoxLayout, QWidget)

from .. import __version__
from ..params import BY_IDX, BY_KEY, GROUPS, PID_COLS, PID_ROWS, PType, group_params
from ..protocol import Motor, MotorInfo, Status, backup_dir, open_link, scan

RISKY_COLOR = "#d9822b"


# ------------------------------------------------------------------------------------------
# background jobs (one worker thread = serialized bus access)
# ------------------------------------------------------------------------------------------
class _Bridge(QObject):
    """Signals emitted from the worker thread; receivers are MainWindow methods (queued to the GUI thread)."""
    text = Signal(str)
    progress = Signal(int, str)
    call = Signal(object, object)


class _Job(QRunnable):
    def __init__(self, bridge: _Bridge, fn, args, kwargs, on_ok, on_err):
        super().__init__()
        self.bridge, self.fn, self.args, self.kwargs = bridge, fn, args, kwargs
        self.on_ok, self.on_err = on_ok, on_err

    def run(self) -> None:
        try:
            r = self.fn(*self.args, **self.kwargs)
        except Exception as e:  # noqa: BLE001 - reported to UI
            traceback.print_exc()
            self.bridge.call.emit(self.on_err, f"{type(e).__name__}: {e}")
            return
        self.bridge.call.emit(self.on_ok, r)


# ------------------------------------------------------------------------------------------
# parameter form
# ------------------------------------------------------------------------------------------
class ParamForm(QWidget):
    def __init__(self, group: str):
        super().__init__()
        self.group = group
        self.form = QFormLayout(self)
        self.form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.ExpandingFieldsGrow)
        self.edits: dict[str, QWidget] = {}
        self.labels: dict[str, QLabel] = {}
        self.read_values: dict[str, float] = {}
        for p in group_params(group, True):
            if p.ptype is PType.BOOL:
                w = QCheckBox()
            else:
                w = QLineEdit()
                w.setPlaceholderText("—")
            text = p.name + (f"  [{p.unit}]" if p.unit and "(" not in p.name else "")
            lab = QLabel(text)
            tip = f"index 0x{p.idx:02X}  key {p.key}" + (f"\n{p.note}" if p.note else "")
            if p.risky:
                lab.setText("⚠ " + text)
                lab.setStyleSheet(f"color:{RISKY_COLOR}")
                tip += "\nRISKY: unlock risky edits to change."
            lab.setToolTip(tip)
            w.setToolTip(tip)
            self.form.addRow(lab, w)
            self.edits[p.key], self.labels[p.key] = w, lab
        self.set_risky_unlocked(False)

    def set_extended(self, ext: bool) -> None:
        for p in group_params(self.group, True):
            if p.extended:
                self.form.setRowVisible(self.labels[p.key], ext)

    def set_risky_unlocked(self, on: bool) -> None:
        for key, w in self.edits.items():
            if BY_KEY[key].risky:
                w.setEnabled(on)

    def set_values(self, vals: dict[str, float]) -> None:
        self.read_values = dict(vals)
        for k, v in vals.items():
            w, p = self.edits.get(k), BY_KEY[k]
            if isinstance(w, QCheckBox):
                w.setChecked(bool(v))
            elif isinstance(w, QLineEdit):
                w.setText(p.display(v))

    def values(self) -> dict[str, float]:
        out = {}
        for k, w in self.edits.items():
            if not self.form.isRowVisible(self.labels[k]):
                continue
            if isinstance(w, QCheckBox):
                out[k] = 1.0 if w.isChecked() else 0.0
            elif w.text().strip():
                try:
                    out[k] = float(w.text())
                except ValueError as e:
                    raise ValueError(f"{BY_KEY[k].name}: '{w.text()}' is not a number") from e
        return out


class PidTable(QTableWidget):
    group = "pid"

    def __init__(self):
        super().__init__(len(PID_ROWS), len(PID_COLS))
        self.setHorizontalHeaderLabels(PID_COLS)
        self.setVerticalHeaderLabels([r[0] for r in PID_ROWS])
        self.cells: dict[str, tuple[int, int]] = {}
        self.read_values: dict[str, float] = {}
        for r, (_, keys) in enumerate(PID_ROWS):
            for c, key in enumerate(keys):
                it = QTableWidgetItem("" if key else "n/a")
                if key:
                    self.cells[key] = (r, c)
                    it.setToolTip(f"index 0x{BY_KEY[key].idx:02X}")
                else:
                    it.setFlags(Qt.ItemFlag.NoItemFlags)
                    it.setForeground(QColor("#888"))
                self.setItem(r, c, it)
        self.horizontalHeader().setStretchLastSection(True)
        self.setMinimumHeight(140)

    def set_values(self, vals):
        self.read_values = dict(vals)
        for k, v in vals.items():
            if k in self.cells:
                self.item(*self.cells[k]).setText(BY_KEY[k].display(v))

    def values(self):
        out = {}
        for k, (r, c) in self.cells.items():
            t = self.item(r, c).text().strip()
            if t:
                out[k] = float(t)
        return out

    def set_extended(self, ext):
        pass

    def set_risky_unlocked(self, on):
        pass


# ------------------------------------------------------------------------------------------
# main window
# ------------------------------------------------------------------------------------------
class MainWindow(QMainWindow):
    def __init__(self, sim: bool = False):
        super().__init__()
        self.setWindowTitle(f"rmdsetup {__version__} — MyActuator setup (native)")
        self.resize(1150, 820)
        self.pool = QThreadPool()
        self.pool.setMaxThreadCount(1)
        self.bridge = _Bridge()
        self.bridge.text.connect(self.log)
        self.bridge.call.connect(self._invoke)
        self._trace_on = False
        self.motor: Motor | None = None
        self.info: MotorInfo | None = None
        self._jobs: set[_Job] = set()
        self._live_busy = False
        self.forms: dict[str, ParamForm | PidTable] = {}
        self.hist = {k: deque(maxlen=600) for k in ("t", "angle", "v2b", "v2a")}

        central = QWidget()
        root = QVBoxLayout(central)
        root.addLayout(self._build_conn_bar(sim))
        self.tabs = QTabWidget()
        self.tabs.addTab(self._scroll(self._build_basic()), "Basic")
        self.tabs.addTab(self._scroll(self._build_advanced()), "Advanced")
        self.tabs.addTab(self._build_run(), "Motor running")
        self.tabs.addTab(self._build_console(), "Console")
        root.addWidget(self.tabs)
        self.setCentralWidget(central)
        self.statusBar().showMessage("not connected")
        self._show_mode()
        self._set_connected(False)
        quit_act = QAction("Quit", self)
        quit_act.setShortcut("Ctrl+Q")
        quit_act.triggered.connect(self.close)
        self.addAction(quit_act)
        self.live_timer = QTimer(self)
        self.live_timer.timeout.connect(self._poll_live)
        self.recip_timer = QTimer(self)
        self.recip_timer.setSingleShot(True)
        self.recip_timer.timeout.connect(self._recip_step)
        self._recip_phase = 0

    # ---------- helpers
    @staticmethod
    def _scroll(w: QWidget) -> QScrollArea:
        s = QScrollArea()
        s.setWidgetResizable(True)
        s.setWidget(w)
        return s

    def _invoke(self, fn, arg) -> None:
        fn(arg)

    def submit(self, fn, *args, ok=None, err=None, **kwargs) -> None:
        token = object()
        self._jobs.add(token)

        def done():
            self._jobs.discard(token)
            self.statusBar().showMessage("ready" if not self._jobs else "busy…")

        def on_ok(r):
            done()
            if ok:
                ok(r)

        def on_err(m):
            done()
            (err or self.error)(m)

        self.statusBar().showMessage("busy…")
        self.pool.start(_Job(self.bridge, fn, args, kwargs, on_ok, on_err))

    def error(self, msg: str) -> None:
        self.log(f"ERROR {msg}")
        QMessageBox.warning(self, "rmdsetup", msg)

    def log(self, text: str) -> None:
        self.console.appendPlainText(f"{time.strftime('%H:%M:%S')} {text}")

    def _need_motor(self) -> bool:
        if not self.motor:
            self.error("Not connected.")
            return False
        return True

    # ---------- connection bar
    def _build_conn_bar(self, sim: bool) -> QHBoxLayout:
        h = QHBoxLayout()
        self.iface = QComboBox()
        self.iface.setEditable(True)
        self.iface.setMinimumWidth(220)
        self._refresh_ifaces(sim)
        refresh = QPushButton("↻")
        refresh.setToolTip("Rescan interfaces")
        refresh.clicked.connect(lambda: self._refresh_ifaces(False))
        self.mid = QSpinBox()
        self.mid.setRange(1, 32)
        self.btn_connect = QPushButton("Connect")
        self.btn_connect.clicked.connect(self._toggle_connect)
        self.btn_scan = QPushButton("Scan IDs")
        self.btn_scan.clicked.connect(self._scan)
        self.unlock = QCheckBox("Unlock risky edits")
        self.unlock.setStyleSheet(f"color:{RISKY_COLOR}")
        self.unlock.toggled.connect(self._unlock_changed)
        self.allow_writes = QCheckBox("Allow writes / motion")
        self.allow_writes.setToolTip("Off = read-only: only read commands are sent (MOTOR OFF/stop always allowed).")
        self.allow_writes.setStyleSheet(f"color:{RISKY_COLOR}")
        self.allow_writes.toggled.connect(self._writes_changed)
        self.mode_label = QLabel()
        self.conn_label = QLabel("disconnected")
        for w in (QLabel("Interface"), self.iface, refresh, QLabel("Motor ID"), self.mid, self.btn_connect,
                  self.btn_scan, self.allow_writes, self.unlock, self.mode_label):
            h.addWidget(w)
        h.addStretch(1)
        h.addWidget(self.conn_label)
        return h

    def _refresh_ifaces(self, sim_first: bool) -> None:
        from ..transports.socketcan import list_interfaces
        from ..transports.usbcanz import list_devices
        items = [f"socketcan:{i}" for i in list_interfaces()]
        items += [f"usbcanz:{n}" for n in range(len(list_devices()))] or ["usbcanz:0"]
        items += [f"rs485:{p}" for p in sorted(glob.glob("/dev/ttyUSB*") + glob.glob("/dev/ttyACM*"))]
        items += ["sim"]
        if sim_first:
            items.insert(0, items.pop())
        cur = self.iface.currentText()
        self.iface.clear()
        self.iface.addItems(items)
        if cur in items:
            self.iface.setCurrentText(cur)

    def _set_connected(self, on: bool) -> None:
        self.btn_connect.setText("Disconnect" if on else "Connect")
        self.iface.setEnabled(not on)
        self.mid.setEnabled(not on)
        for i in range(3):
            self.tabs.widget(i).setEnabled(on)
        self.conn_label.setText("connected" if on else "disconnected")

    def _toggle_connect(self) -> None:
        if self.motor:
            self._disconnect()
            return
        url, mid = self.iface.currentText().strip(), self.mid.value()
        read_only = not self.allow_writes.isChecked()

        def connect():
            link = open_link(url, mid)
            link.read_only = read_only
            link.trace = lambda d, b: self.bridge.text.emit(f"{d} {b.hex(' ')}") if self._trace_on else None
            m = Motor(link)
            try:
                info = m.read_info()
            except Exception:
                link.close()
                raise
            return m, info

        self.log(f"connecting {url} id {mid} …")
        self.submit(connect, ok=self._connected)

    def _connected(self, res) -> None:
        self.motor, self.info = res
        self._set_connected(True)
        self._show_info(self.info)
        for f in self.forms.values():
            f.set_extended(self.info.extended)
        self.log(f"connected: {self.info.name} fw {self.info.firmware} ratio {self.info.reduction_ratio}")
        self._read_all()
        if getattr(self, "auto_live", False):
            self.tabs.setCurrentIndex(2)
            self.live.setChecked(True)

    def _disconnect(self) -> None:
        self.live.setChecked(False)
        self._recip_stop()
        m, self.motor = self.motor, None
        if m:
            self.submit(m.link.close)
        self._set_connected(False)
        self.log("disconnected")

    def _scan(self) -> None:
        url = self.iface.currentText().strip()
        if url.startswith("rs485"):
            self.error("Scan is CAN only.")
            return
        if self.motor:
            t = getattr(self.motor.link, "transport", None)
            self.submit(scan, t, ok=lambda ids: self.log(f"motors found: {ids or 'none'}"))
            return

        def do():
            from ..protocol import open_transport
            t = open_transport(url)
            try:
                return scan(t)
            finally:
                t.close()
        self.submit(do, ok=lambda ids: self.log(f"motors found: {ids or 'none'}"))

    def _writes_changed(self, on: bool) -> None:
        if on and QMessageBox.question(
                self, "Allow writes / motion",
                "Leave read-only mode?\nParameter writes, flash saves, calibration, ID change, reboot and motion "
                "commands will be sent to the motor.\nA backup of all parameters is taken before the first write.") \
                != QMessageBox.StandardButton.Yes:
            self.allow_writes.setChecked(False)
            return
        if self.motor:
            self.motor.link.read_only = not on
        self._show_mode()

    def _show_mode(self) -> None:
        ro = not self.allow_writes.isChecked()
        self.mode_label.setText("READ-ONLY" if ro else "WRITES ENABLED")
        self.mode_label.setStyleSheet("color:#2e7d32;font-weight:bold" if ro else f"color:{RISKY_COLOR};font-weight:bold")

    def _unlock_changed(self, on: bool) -> None:
        if on and QMessageBox.question(
                self, "Unlock risky edits",
                "Risky parameters (pole pairs, encoder, phase order, current sense, limits…) can make the motor "
                "stop working until restored.\nA backup is taken automatically before any write.\n\nUnlock?") \
                != QMessageBox.StandardButton.Yes:
            self.unlock.setChecked(False)
            return
        for f in self.forms.values():
            f.set_risky_unlocked(on)

    # ---------- Basic tab
    def _build_basic(self) -> QWidget:
        w = QWidget()
        g = QGridLayout(w)
        info = QGroupBox("Motor info")
        fl = QFormLayout(info)
        self.info_labels = {}
        for key, title in (("name", "Name"), ("motor_number", "Motor number"), ("firmware", "Firmware"),
                           ("factory_time", "Factory date"), ("reduction_ratio", "Reduction ratio"),
                           ("variant", "Variant tag"), ("calibrated", "Encoder calibrated"),
                           ("angle", "Angle (°)")):
            lab = QLabel("—")
            lab.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            fl.addRow(title, lab)
            self.info_labels[key] = lab
        row = QHBoxLayout()
        self.new_id = QSpinBox()
        self.new_id.setRange(1, 32)
        b = QPushButton("Change ID…")
        b.clicked.connect(self._change_id)
        row.addWidget(self.new_id)
        row.addWidget(b)
        fl.addRow("New CAN ID", row)
        b = QPushButton("Read info")
        b.clicked.connect(lambda: self._need_motor() and self.submit(self.motor.read_info, ok=self._show_info))
        fl.addRow(b)
        g.addWidget(info, 0, 0)

        enc = QGroupBox("Encoder / calibration")
        v = QVBoxLayout(enc)
        self.forms["encoder"] = ParamForm("encoder")
        v.addWidget(self.forms["encoder"])
        self.calib_bar = QProgressBar()
        self.calib_label = QLabel("")
        h = QHBoxLayout()
        b1 = QPushButton("Calibrate encoder…")
        b1.clicked.connect(self._calibrate)
        b2 = QPushButton("Set current position as zero…")
        b2.clicked.connect(self._set_zero)
        h.addWidget(b1)
        h.addWidget(b2)
        v.addLayout(h)
        v.addWidget(self.calib_bar)
        v.addWidget(self.calib_label)
        v.addLayout(self._rw_buttons("encoder"))
        g.addWidget(enc, 0, 1, 2, 1)

        pid = QGroupBox("PID (D-axis loop is not exposed by the firmware)")
        v = QVBoxLayout(pid)
        self.forms["pid"] = PidTable()
        v.addWidget(self.forms["pid"])
        v.addLayout(self._rw_buttons("pid"))
        g.addWidget(pid, 1, 0)
        self.bridge.progress.connect(self._calib_progress)
        return w

    def _rw_buttons(self, group: str) -> QHBoxLayout:
        h = QHBoxLayout()
        r = QPushButton("Read")
        r.clicked.connect(lambda: self._read_group(group))
        s = QPushButton("Save to motor…")
        s.clicked.connect(lambda: self._save_group(group))
        h.addStretch(1)
        h.addWidget(r)
        h.addWidget(s)
        return h

    def _show_info(self, info: MotorInfo) -> None:
        self.info = info
        for k, lab in self.info_labels.items():
            v = getattr(info, k, None)
            lab.setText("—" if v is None else (f"0x{v:08X}" + (" (extended)" if info.extended else ""))
                        if k == "variant" else str(v))

    # ---------- Advanced tab
    def _build_advanced(self) -> QWidget:
        w = QWidget()
        g = QGridLayout(w)
        for col, group in enumerate(("protection", "planning", "motor")):
            box = QGroupBox(GROUPS[group])
            v = QVBoxLayout(box)
            self.forms[group] = ParamForm(group)
            v.addWidget(self.forms[group])
            v.addStretch(1)
            v.addLayout(self._rw_buttons(group))
            g.addWidget(box, 0, col)
        h = QHBoxLayout()
        for text, fn in (("Read all", self._read_all), ("Backup to file", self._backup),
                         ("Restore from backup…", self._restore), ("Export XLSX…", self._export_xlsx),
                         ("Import XLSX…", self._import_xlsx), ("Open backup folder", self._open_backups)):
            b = QPushButton(text)
            b.clicked.connect(fn)
            h.addWidget(b)
        g.addLayout(h, 1, 0, 1, 3)
        return w

    def _read_group(self, group: str) -> None:
        if self._need_motor():
            self.submit(self.motor.read_group, group, ok=lambda v: self.forms[group].set_values(v))

    def _read_all(self) -> None:
        if not self._need_motor():
            return

        def do():
            return {g: self.motor.read_group(g) for g in self.forms}

        def show(res):
            for g, vals in res.items():
                self.forms[g].set_values(vals)
            self.log("all parameters read")
        self.submit(do, ok=show)

    def _save_group(self, group: str) -> None:
        if not self._need_motor():
            return
        form = self.forms[group]
        try:
            vals = form.values()
        except ValueError as e:
            self.error(str(e))
            return
        changed = {k: v for k, v in vals.items()
                   if k not in form.read_values or abs(BY_KEY[k].coerce(form.read_values[k]) - BY_KEY[k].coerce(v)) > 1e-9}
        if not changed:
            self.log(f"[{group}] nothing changed")
            return
        lines = [f"{'⚠ ' if BY_KEY[k].risky else ''}{BY_KEY[k].name}: "
                 f"{BY_KEY[k].display(form.read_values.get(k))} → {BY_KEY[k].display(v)}" for k, v in changed.items()]
        extra = "\nThe motor will REBOOT after saving." if group == "encoder" else ""
        if QMessageBox.question(self, "Save to motor",
                                f"Write and save to flash ({GROUPS[group]}):\n\n" + "\n".join(lines) +
                                f"\n\nA backup is taken first.{extra}") != QMessageBox.StandardButton.Yes:
            return
        risky = self.unlock.isChecked()

        def do():
            done = self.motor.write_group(group, changed, allow_risky=risky, only_changed=False,
                                          progress=self.bridge.text.emit)
            return done, self.motor.read_group(group)

        def ok(res):
            done, vals = res
            form.set_values(vals)
            self.log(f"[{group}] saved: {', '.join(done)}")
        self.submit(do, ok=ok)

    def _backup(self) -> None:
        if self._need_motor():
            self.submit(self.motor.backup, "manual", ok=lambda p: self.log(f"backup: {p}"))

    def _restore(self) -> None:
        if not self._need_motor():
            return
        path, _ = QFileDialog.getOpenFileName(self, "Restore backup", str(backup_dir()), "JSON (*.json)")
        if not path:
            return
        data = json.loads(Path(path).read_text())
        if data.get("motor_id") != self.motor.motor_id and QMessageBox.question(
                self, "Restore", f"Backup is from motor {data.get('motor_id')}, connected motor is "
                                 f"{self.motor.motor_id}. Continue?") != QMessageBox.StandardButton.Yes:
            return
        if QMessageBox.question(self, "Restore", "Write all groups (except info) from this backup?\n"
                                "Risky parameters are only written if 'Unlock risky edits' is on.") \
                != QMessageBox.StandardButton.Yes:
            return
        risky = self.unlock.isChecked()
        self.submit(self.motor.restore, path, allow_risky=risky, progress=self.bridge.text.emit,
                    ok=lambda r: (self.log(f"restored: {r}"), self._read_all()))

    def _export_xlsx(self) -> None:
        if not self._need_motor():
            return
        path, _ = QFileDialog.getSaveFileName(self, "Export", f"motor{self.motor.motor_id}.xlsx", "Excel (*.xlsx)")
        if path:
            from ..xlsx import export_xlsx
            self.submit(self.motor.read_all, ok=lambda d: (export_xlsx(d, path), self.log(f"exported {path}")))

    def _import_xlsx(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Import", "", "Excel (*.xlsx)")
        if not path:
            return
        from ..xlsx import import_xlsx
        data = import_xlsx(path)
        for g, vals in data.items():
            if g in self.forms:
                f = self.forms[g]
                keep = dict(f.read_values)
                f.set_values(vals)
                f.read_values = keep  # so Save shows the diff against the motor
        self.log(f"imported {path} into the forms — review and press Save per group")

    def _open_backups(self) -> None:
        from PySide6.QtCore import QUrl
        from PySide6.QtGui import QDesktopServices
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(backup_dir())))

    # ---------- dangerous actions
    def _calibrate(self) -> None:
        if not self._need_motor():
            return
        if QMessageBox.warning(self, "Encoder calibration",
                               "The rotor will turn by itself during calibration.\n"
                               "Remove any load from the output, keep hands clear, power supply able to deliver "
                               "the calibration current.\n\nStart calibration?",
                               QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No) \
                != QMessageBox.StandardButton.Yes:
            return

        def do():
            self.motor.backup("before-calibration")
            return self.motor.calibrate(progress=lambda p, s: self.bridge.progress.emit(p, s))

        def ok(res):
            good, val = res
            self.log(f"calibration {'OK' if good else 'FAILED'} (0x12 = {val})")
            self._read_group("encoder")
        self.submit(do, ok=ok)

    def _calib_progress(self, pct: int, text: str) -> None:
        self.calib_bar.setValue(pct)
        self.calib_label.setText(text)

    def _set_zero(self) -> None:
        if self._need_motor() and QMessageBox.question(
                self, "Set zero", "Write the current position as zero to ROM (flash write) and reboot the motor?") \
                == QMessageBox.StandardButton.Yes:
            self.submit(self.motor.set_zero_here, ok=lambda _: self.log("zero written, motor rebooted"))

    def _change_id(self) -> None:
        if not self._need_motor():
            return
        new = self.new_id.value()
        if new == self.motor.motor_id:
            return
        if QMessageBox.question(self, "Change ID", f"Change motor ID {self.motor.motor_id} → {new} and reboot?\n"
                                "Make sure no other motor on the bus already uses this ID.") \
                != QMessageBox.StandardButton.Yes:
            return

        def ok(_):
            self.mid.setValue(new)
            self.log(f"motor ID changed to {new}")
        self.submit(self.motor.change_id, new, ok=ok)

    # ---------- Motor running tab
    def _build_run(self) -> QWidget:
        w = QWidget()
        g = QGridLayout(w)
        ctl = QGroupBox("Command")
        f = QFormLayout(ctl)
        self.mode = QComboBox()
        self.mode.addItems(["Position (A4)", "Increment (A8)", "Speed (A2)", "Current (A1)"])
        self.sp_pos = self._dspin(-1e6, 1e6, 0, " °")
        self.sp_speed = self._dspin(0, 1e5, 60, " rpm")
        self.sp_rpm = self._dspin(-1e5, 1e5, 0, " rpm")
        self.sp_cur = self._dspin(-50, 50, 0, " A")
        f.addRow("Mode", self.mode)
        f.addRow("Position / increment", self.sp_pos)
        f.addRow("Speed limit (pos modes)", self.sp_speed)
        f.addRow("Speed (speed mode)", self.sp_rpm)
        f.addRow("Current (current mode)", self.sp_cur)
        note = QLabel("Scaling as the vendor tool: speeds are divided by the reduction ratio.")
        note.setWordWrap(True)
        note.setStyleSheet("color:#888")
        f.addRow(note)
        h = QHBoxLayout()
        run = QPushButton("Run")
        run.clicked.connect(self._run)
        off = QPushButton("MOTOR OFF")
        off.setStyleSheet("background:#b33;color:white;font-weight:bold")
        off.clicked.connect(self._motor_off)
        rst = QPushButton("Reboot")
        rst.clicked.connect(lambda: self._need_motor() and self.submit(self.motor.reboot))
        for b in (run, off, rst):
            h.addWidget(b)
        f.addRow(h)
        h2 = QHBoxLayout()
        bra, brl = QPushButton("Brake release (0x77)"), QPushButton("Brake lock (0x78)")
        bra.setToolTip("Braked motors: release the brake before current mode (V4.4 protocol).")
        bra.clicked.connect(lambda: self._need_motor() and self.submit(self.motor.brake_release))
        brl.clicked.connect(lambda: self._need_motor() and self.submit(self.motor.brake_lock))
        h2.addWidget(bra)
        h2.addWidget(brl)
        f.addRow(h2)
        g.addWidget(ctl, 0, 0)

        rec = QGroupBox("Reciprocating test (A4)")
        f2 = QFormLayout(rec)
        self.r_pos1, self.r_spd1, self.r_ms1 = self._dspin(-1e6, 1e6, 0, " °"), self._dspin(0, 1e5, 60, " rpm"), \
            self._dspin(10, 1e6, 1000, " ms")
        self.r_pos2, self.r_spd2, self.r_ms2 = self._dspin(-1e6, 1e6, 90, " °"), self._dspin(0, 1e5, 60, " rpm"), \
            self._dspin(10, 1e6, 1000, " ms")
        for lab, sp in (("Pos 1", self.r_pos1), ("Speed 1", self.r_spd1), ("Time 1", self.r_ms1),
                        ("Pos 2", self.r_pos2), ("Speed 2", self.r_spd2), ("Time 2", self.r_ms2)):
            f2.addRow(lab, sp)
        h = QHBoxLayout()
        b1, b2 = QPushButton("Start"), QPushButton("Stop")
        b1.clicked.connect(self._recip_start)
        b2.clicked.connect(self._recip_stop)
        h.addWidget(b1)
        h.addWidget(b2)
        f2.addRow(h)
        g.addWidget(rec, 1, 0)

        st = QGroupBox("Status")
        f3 = QFormLayout(st)
        self.st = {}
        for k, t in (("angle", "Angle (°)"), ("value_2b", "Rotor speed (rpm, 0x2B)"), ("value_2a", "Iq current (A, 0x2A)"),
                     ("voltage", "Bus voltage (V)"), ("temp", "Motor temp (°C)"), ("board_temp", "MOS temp (°C)"),
                     ("brake_released", "Brake released"),
                     ("errors", "Errors")):
            lab = QLabel("—")
            lab.setFont(QFont("monospace"))
            f3.addRow(t, lab)
            self.st[k] = lab
        h = QHBoxLayout()
        self.live = QCheckBox("Live")
        self.live.toggled.connect(self._live_toggled)
        self.live_ms = QSpinBox()
        self.live_ms.setRange(20, 5000)
        self.live_ms.setValue(100)
        self.live_ms.setSuffix(" ms")
        h.addWidget(self.live)
        h.addWidget(self.live_ms)
        f3.addRow(h)
        g.addWidget(st, 2, 0)

        try:
            import pyqtgraph as pg
            pg.setConfigOptions(antialias=True)
            plots = pg.GraphicsLayoutWidget()
            self.curves = {}
            for i, (k, t) in enumerate((("angle", "Angle (°)"), ("v2b", "Rotor rpm"), ("v2a", "Iq (A)"))):
                p = plots.addPlot(row=i, col=0, title=t)
                p.showGrid(x=True, y=True, alpha=0.3)
                self.curves[k] = p.plot(pen=pg.mkPen(width=2))
            g.addWidget(plots, 0, 1, 3, 1)
        except ImportError:
            self.curves = {}
            g.addWidget(QLabel("install python-pyqtgraph for live plots"), 0, 1, 3, 1)
        g.setColumnStretch(1, 2)
        return w

    @staticmethod
    def _dspin(lo, hi, val, suffix) -> QDoubleSpinBox:
        s = QDoubleSpinBox()
        s.setRange(lo, hi)
        s.setDecimals(2)
        s.setValue(val)
        s.setSuffix(suffix)
        return s

    def _run(self) -> None:
        if not self._need_motor():
            return
        m, i = self.motor, self.mode.currentIndex()
        if i == 0:
            self.submit(m.run_position, self.sp_pos.value(), self.sp_speed.value())
        elif i == 1:
            self.submit(m.run_increment, self.sp_pos.value(), self.sp_speed.value())
        elif i == 2:
            self.submit(m.run_speed, self.sp_rpm.value())
        else:
            self.submit(m.run_current, self.sp_cur.value())
        if not self.live.isChecked():
            self.live.setChecked(True)

    def _motor_off(self) -> None:
        self._recip_stop()
        if self.motor:
            self.submit(self.motor.motor_off)

    def _recip_start(self) -> None:
        if self._need_motor():
            self._recip_phase = 0
            self._recip_step()

    def _recip_step(self) -> None:
        if not self.motor:
            return
        if self._recip_phase % 2 == 0:
            self.submit(self.motor.run_position, self.r_pos1.value(), self.r_spd1.value())
            self.recip_timer.start(int(self.r_ms1.value()))
        else:
            self.submit(self.motor.run_position, self.r_pos2.value(), self.r_spd2.value())
            self.recip_timer.start(int(self.r_ms2.value()))
        self._recip_phase += 1

    def _recip_stop(self) -> None:
        self.recip_timer.stop()

    def _live_toggled(self, on: bool) -> None:
        if on:
            self.live_timer.start(self.live_ms.value())
        else:
            self.live_timer.stop()

    def _poll_live(self) -> None:
        if not self.motor or self._live_busy:
            return
        self._live_busy = True
        self.live_timer.setInterval(self.live_ms.value())

        def ok(s: Status):
            self._live_busy = False
            self._show_status(s)

        def err(msg):
            self._live_busy = False
            self.st["errors"].setText(msg)
        self.submit(self.motor.live, ok=ok, err=err)

    def _show_status(self, s: Status) -> None:
        for k in ("angle", "value_2b", "value_2a", "voltage", "temp", "board_temp", "brake_released"):
            v = getattr(s, k)
            self.st[k].setText("—" if v is None else (f"{v:.3f}" if isinstance(v, float) else str(v)))
        self.st["errors"].setText(", ".join(s.errors) or "none")
        self.st["errors"].setStyleSheet("color:#c33;font-weight:bold" if s.errors else "")
        self.hist["t"].append(s.t)
        self.hist["angle"].append(s.angle or 0.0)
        self.hist["v2b"].append(s.value_2b or 0.0)
        self.hist["v2a"].append(s.value_2a or 0.0)
        if self.curves:
            t0 = self.hist["t"][-1]
            xs = [t - t0 for t in self.hist["t"]]
            for k, c in self.curves.items():
                c.setData(xs, list(self.hist[k]))

    # ---------- Console tab
    def _build_console(self) -> QWidget:
        w = QWidget()
        v = QVBoxLayout(w)
        self.console = QPlainTextEdit()
        self.console.setReadOnly(True)
        self.console.setFont(QFont("monospace"))
        self.console.setMaximumBlockCount(5000)
        v.addWidget(self.console)
        h = QHBoxLayout()
        self.trace = QCheckBox("Trace frames")
        self.trace.toggled.connect(lambda v: setattr(self, "_trace_on", v))
        self.raw = QLineEdit()
        self.raw.setPlaceholderText("raw command hex, e.g. 9a   or   c0 00 0c 01")
        self.raw.returnPressed.connect(self._send_raw)
        b = QPushButton("Send")
        b.clicked.connect(self._send_raw)
        self.pidx = QLineEdit()
        self.pidx.setPlaceholderText("param idx / key")
        self.pidx.setMaximumWidth(160)
        rb = QPushButton("Read param")
        rb.clicked.connect(self._read_one)
        for x in (self.trace, self.raw, b, self.pidx, rb):
            h.addWidget(x)
        v.addLayout(h)
        return w

    def _send_raw(self) -> None:
        if not self._need_motor():
            return
        try:
            data = bytes.fromhex(self.raw.text().replace(",", " "))
        except ValueError:
            self.error("Not valid hex.")
            return
        if data and data[0] in (0xC0,) and len(data) > 3 and data[3] == 0 or data[:1] in (b"\xc1", b"\x64", b"\x20"):
            if QMessageBox.question(self, "Raw write", f"{data.hex(' ')} writes to the motor. Send?") \
                    != QMessageBox.StandardButton.Yes:
                return
        self.submit(self.motor.link.request, data, ok=lambda r: self.log(f"reply {r.hex(' ') if r else None}"))

    def _read_one(self) -> None:
        if not self._need_motor():
            return
        t = self.pidx.text().strip()
        p = BY_KEY.get(t)
        try:
            idx = p.idx if p else int(t, 0)
        except ValueError:
            self.error("Unknown parameter.")
            return
        name = BY_IDX[idx].name if idx in BY_IDX else f"idx 0x{idx:02X}"
        self.submit(self.motor.read_param, idx, ok=lambda v: self.log(f"{name} = {v}"))

    def closeEvent(self, ev) -> None:  # noqa: N802 - Qt API
        self.live_timer.stop()
        self.recip_timer.stop()
        if self.motor:
            try:
                self.motor.link.close()
            except Exception:  # noqa: BLE001
                pass
        self.pool.waitForDone(2000)
        super().closeEvent(ev)


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv if argv is None else argv
    app = QApplication(argv)
    app.setApplicationName("rmdsetup")
    win = MainWindow(sim="--sim" in argv)
    if "--iface" in argv and argv.index("--iface") + 1 < len(argv):
        win.iface.setCurrentText(argv[argv.index("--iface") + 1])
    if "--id" in argv and argv.index("--id") + 1 < len(argv):
        win.mid.setValue(int(argv[argv.index("--id") + 1]))
    win.show()
    if "--connect" in argv:          # connect (read-only unless writes are enabled) and start the live view
        win.auto_live = True
        QTimer.singleShot(300, win._toggle_connect)
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
