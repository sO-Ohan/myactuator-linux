"""rmdsetup-gui: native PySide6 replacement for MYACTUATOR Setup Software."""
from __future__ import annotations

import glob
import json
import struct
import sys
import time
import traceback
from collections import deque
from pathlib import Path

from PySide6.QtCore import QObject, QRunnable, Qt, QThreadPool, QTimer, Signal
from PySide6.QtGui import QAction, QColor, QFont, QKeySequence, QShortcut
from PySide6.QtWidgets import (QApplication, QButtonGroup, QCheckBox, QComboBox, QDoubleSpinBox, QFileDialog,
                               QFormLayout, QFrame, QSizePolicy, QStackedWidget,
                               QGridLayout, QGroupBox, QHBoxLayout, QLabel, QLineEdit, QMainWindow,
                               QMessageBox, QPlainTextEdit, QProgressBar, QPushButton, QScrollArea,
                               QSpinBox, QTableWidget, QTableWidgetItem, QTabWidget, QVBoxLayout, QWidget)

from .. import __version__
from ..params import BY_IDX, BY_KEY, ERROR_BITS, GROUPS, PID_COLS, PID_ROWS, PType, group_params
from ..specs import find_spec
from ..protocol import Motor, MotorInfo, Status, backup_dir, open_link, scan
from .theme import COLORS, PLOT_COLORS, THEME_NAME, apply_theme, save_theme, style_plot
from .widgets import ArcGauge, LedPanel, Pill, ValueTile

RISKY_COLOR = COLORS["warn"]


def log_path() -> Path:
    import os
    base = Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local" / "state")
    return base / "rmdsetup" / "gui.log"

MONO = QFont("JetBrains Mono")
MONO.setStyleHint(QFont.StyleHint.Monospace)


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
        self.form.setVerticalSpacing(3)
        self.form.setContentsMargins(2, 2, 2, 2)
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
            if not isinstance(w, QCheckBox):
                w.setMaximumWidth(240)
            lab = QLabel(text)
            tip = f"index 0x{p.idx:02X}  key {p.key}" + (f"\n{p.note}" if p.note else "")
            if p.risky:
                lab.setText("▲ " + text)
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
        self._build_theme_menu()
        self.resize(1440, 940)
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
        self.hist = {k: deque(maxlen=6000) for k in ("t", "angle", "out_rpm", "iq")}
        self.last_status: Status | None = None
        self._jog_dir = 0
        self._moved = False
        self._tripped = False
        self._fails = 0
        self._last_ok = 0.0
        self._hb_busy = False
        self._poll_times: deque = deque(maxlen=20)

        central = QWidget()
        root = QVBoxLayout(central)
        root.setContentsMargins(8, 6, 8, 2)
        root.setSpacing(6)
        root.addLayout(self._build_conn_bar(sim))
        hdr = self._build_header()
        hdr.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Maximum)
        root.addWidget(hdr)
        self.banner = QLabel("")
        self.banner.setWordWrap(True)
        self.banner.setStyleSheet(f"background:{COLORS['bad']}; color:white; font-weight:bold; padding:8px 12px;"
                                  f" border-radius:0;")
        self.banner.setVisible(False)
        root.addWidget(self.banner)
        self.tabs = QTabWidget()
        self.tabs.addTab(self._scroll(self._build_basic()), "Motor && encoder")
        self.tabs.addTab(self._scroll(self._build_advanced()), "Parameters")
        self.tabs.addTab(self._build_run(), "Drive")
        self.tabs.addTab(self._build_console(), "Console")
        root.addWidget(self.tabs, 1)
        self.setCentralWidget(central)
        self.statusBar().showMessage("not connected")
        self.sb_rate = QLabel("")
        self.sb_rate.setProperty("role", "muted")
        self.statusBar().addPermanentWidget(self.sb_rate)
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
        self.autostop_timer = QTimer(self)
        self.autostop_timer.setSingleShot(True)
        self.autostop_timer.timeout.connect(self._autostop)
        self.jog_timer = QTimer(self)
        self.jog_timer.setInterval(100)
        self.jog_timer.timeout.connect(self._jog_send)
        self.hb_timer = QTimer(self)
        self.hb_timer.timeout.connect(self._heartbeat)
        for key, fn in ((Qt.Key.Key_Escape, self._motor_off), (Qt.Key.Key_F5, self._run), (Qt.Key.Key_F6, self._stop)):
            sc = QShortcut(QKeySequence(key), self)
            sc.setContext(Qt.ShortcutContext.ApplicationShortcut)
            sc.activated.connect(fn)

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
            self.statusBar().showMessage("ready" if not self._jobs else "working…")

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
        try:
            p = log_path()
            p.parent.mkdir(parents=True, exist_ok=True)
            with p.open("a") as f:
                f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} {text}\n")
        except OSError:
            pass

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
        self.iface.setMinimumWidth(150)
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
        self.btn_connect.setProperty("variant", "primary")
        self.mode_label = Pill("READ-ONLY", "ok")
        self.conn_label = Pill("disconnected", "idle")
        self.iface.setToolTip("Interface")
        self.mid.setPrefix("ID ")
        self.mid.setToolTip("Motor CAN ID")
        for w in (self.iface, refresh, self.mid, self.btn_connect, self.btn_scan):
            h.addWidget(w)
        h.addStretch(1)
        h.addWidget(self.conn_label)
        h2 = QHBoxLayout()
        for w in (self.allow_writes, self.unlock):
            h2.addWidget(w)
        h2.addStretch(1)
        h2.addWidget(self.mode_label)
        self.status_pills = h2                 # fault / brake pills are added here by _build_header
        v = QVBoxLayout()
        v.setSpacing(4)
        v.addLayout(h)
        v.addLayout(h2)
        return v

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
        self.conn_label.set_state(f"connected · ID {self.mid.value()}" if on else "disconnected", "ok" if on else "idle")
        if not on:
            for t in getattr(self, "tiles", {}).values():
                t.set_value(None)
            self.leds.set_unknown()
            self.flags_card.setVisible(False)
            self.fault_pill.set_state("faults —", "idle")
            self.brake_pill.set_state("brake —", "idle")
        self._update_motion_enabled()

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
        self._arm()
        if getattr(self, "auto_live", False):
            self.tabs.setCurrentIndex(2)
            self.live.setChecked(True)

    def _disconnect(self) -> None:
        self.live.setChecked(False)
        if self._armed():
            self._disarm()                      # queued before the close below (single worker, FIFO)
        self._recip_stop()
        self.autostop_timer.stop()
        self._jog_halt()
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
            if on:
                self.motor.link.read_only = False
                self._arm()
            else:
                self._disarm()
        self._show_mode()

    def _show_mode(self) -> None:
        ro = not self.allow_writes.isChecked()
        self.mode_label.set_state("READ-ONLY" if ro else "WRITES ENABLED", "ok" if ro else "warn")
        self._update_motion_enabled()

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
        fl.setVerticalSpacing(2)
        self.info_labels = {}
        for key, title in (("name", "Name"), ("motor_number", "Motor number"), ("firmware", "Firmware"),
                           ("factory_time", "Factory date"), ("reduction_ratio", "Reduction ratio"),
                           ("variant", "Variant tag"), ("angle", "Angle at connect (°)")):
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

        ds = QGroupBox("Datasheet (MyActuator spec sheet, for reference)")
        self.ds_form = QFormLayout(ds)
        self.ds_form.setVerticalSpacing(2)
        self.ds_labels = {}
        for key, title in (("model", "Model"), ("voltage", "Voltage min / rated / max"),
                           ("current", "Rated / peak current"), ("torque", "Rated / peak torque"),
                           ("kt", "Torque constant"), ("speed", "Rated speed (output)"), ("gear_ratio", "Gear ratio"),
                           ("pole_pairs", "Pole pairs"), ("encoder", "Encoder"), ("weight", "Weight"),
                           ("comms", "Interfaces")):
            lab = QLabel("—")
            lab.setWordWrap(True)
            lab.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            self.ds_form.addRow(title, lab)
            self.ds_labels[key] = lab
        note = QLabel("The motor's stored parameters are authoritative. Never copy datasheet values into risky "
                      "parameters: e.g. this X4-36 stores 13 pole pairs while its sheet says 11.")
        note.setWordWrap(True)
        note.setProperty("role", "muted")
        self.ds_form.addRow(note)
        g.addWidget(ds, 1, 0)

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
        g.addWidget(enc, 0, 1, 3, 1)

        pid = QGroupBox("PID (D-axis loop is not exposed by the firmware)")
        v = QVBoxLayout(pid)
        self.forms["pid"] = PidTable()
        v.addWidget(self.forms["pid"])
        v.addLayout(self._rw_buttons("pid"))
        g.addWidget(pid, 2, 0)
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
            if v is None:
                text = "—"
            elif k == "variant":
                text = f"0x{v:08X}" + ("  (extended firmware)" if info.extended else "")
            elif k == "firmware" and len(str(v)) == 10:
                text = f"{v}   (build {str(v)[:4]}-{str(v)[4:6]}-{str(v)[6:8]} #{str(v)[8:]})"
            elif k == "factory_time" and len(str(v)) == 6:
                text = f"{v}   (20{str(v)[:2]}-{str(v)[2:4]}-{str(v)[4:]})"
            elif k == "angle":
                text = f"{v:.2f}"
            else:
                text = str(v)
            lab.setText(text)
        self._fill_datasheet()

    def _fill_datasheet(self) -> None:
        sp = find_spec(self.info.name if self.info else None)
        if not sp:
            for lab in self.ds_labels.values():
                lab.setText("—")
            self.ds_labels["model"].setText("no datasheet match for this name")
            return

        def f(*keys, unit="", sep=" / "):
            vals = [sp.get(k) for k in keys]
            return sep.join("—" if v is None else f"{v:g}" if isinstance(v, (int, float)) else str(v)
                            for v in vals) + (f" {unit}" if unit else "")
        mot_pp = self.forms.get("encoder") and self.forms["encoder"].read_values.get("pole_pairs")
        pp = f("pole_pairs")
        if mot_pp is not None and sp.get("pole_pairs") is not None and int(mot_pp) != sp["pole_pairs"]:
            pp += f"   ! motor stores {int(mot_pp)} (motor wins)"
        ratio = f("gear_ratio")
        if self.info and self.info.reduction_ratio and sp.get("gear_ratio") and \
                abs(self.info.reduction_ratio - sp["gear_ratio"]) > 0.01:
            ratio += f"   ! motor stores {self.info.reduction_ratio:g}"
        rows = {"model": sp.get("model", "—"), "voltage": f("voltage_min_V", "voltage_rated_V", "voltage_max_V", unit="V"),
                "current": f("rated_current_A", "peak_current_A", unit="A"),
                "torque": f("rated_torque_Nm", "peak_torque_Nm", unit="Nm"), "kt": f("kt_Nm_per_A", unit="Nm/A"),
                "speed": f("rated_speed_rpm", unit="rpm"), "gear_ratio": ratio, "pole_pairs": pp,
                "encoder": f("encoder_type"), "weight": f("weight_kg", unit="kg"), "comms": f("comms")}
        for k, v in rows.items():
            self.ds_labels[k].setText(v)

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
            self._fill_datasheet()
            self._update_preview()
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
        lines = [f"{'▲ ' if BY_KEY[k].risky else ''}{BY_KEY[k].name}: "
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

    def _read_zero(self) -> None:
        if self._need_motor():
            self.submit(self.motor.read_zero_offset, ok=lambda off: self.zero_lbl.setText(
                f"Zero offset: {off} pulses (0x62)" + (f" · angle now {self._current_angle():+.2f}°"
                                                       if self._current_angle() is not None else "")))

    def _set_zero(self) -> None:
        if not self._motion_allowed():
            return
        ang = self._current_angle()
        msg = ("Make the current position 0°?\n\n" + (f"Angle now: {ang:+.2f}°\n" if ang is not None else "") +
               "The motor turns OFF (shaft free), the zero is written to ROM (flash) and the motor reboots.\n"
               "The old offset is saved so you can undo it.")
        if QMessageBox.question(self, "Set zero here", msg) != QMessageBox.StandardButton.Yes:
            return
        self._jog_halt()
        self.autostop_timer.stop()
        self.recip_timer.stop()

        def ok(res):
            old, new = res
            self._last_zero_old = old
            self._moved = False
            self.zero_lbl.setText(f"Zero offset: {new} pulses (was {old}) · this position is now 0°")
            self.log(f"ZERO set: offset {old} -> {new} (0x64, rebooted). Undo restores {old}.")
            if self._armed() and self.fs_comm.value():      # reboot cleared the watchdog setting: re-arm
                self._arm()
        self.submit(self.motor.set_zero_here, ok=ok)

    def _restore_zero(self) -> None:
        if not self._motion_allowed():
            return
        from PySide6.QtWidgets import QInputDialog
        default = getattr(self, "_last_zero_old", None)
        if default is None:                     # newest saved record for this motor ID
            recs = sorted(backup_dir().glob(f"zero-id{self.motor.motor_id}-*.json"))
            if recs:
                default = json.loads(recs[-1].read_text()).get("old_offset")
        val, ok = QInputDialog.getInt(self, "Write zero offset (0x63)",
                                      "Zero offset to write (pulses). Pre-filled with the offset before your last "
                                      "'Set zero here':", int(default or 0), -2**31, 2**31 - 1)
        if not ok or QMessageBox.question(self, "Write zero offset",
                                          f"Write zero offset {val} to ROM and reboot the motor (it turns OFF)?") \
                != QMessageBox.StandardButton.Yes:
            return

        def done(_):
            self._moved = False
            self.zero_lbl.setText(f"Zero offset: {val} pulses (written with 0x63)")
            self.log(f"ZERO offset written: {val} (0x63, rebooted)")
            if self._armed() and self.fs_comm.value():
                self._arm()
        self.submit(self.motor.write_zero_offset, val, ok=done)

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

    # ---------- header dashboard (visible on every tab)
    def _build_header(self) -> QWidget:
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(6)
        row = QHBoxLayout()
        row.setSpacing(8)
        self.tiles: dict[str, ValueTile] = {}
        for key, title, unit, fmt in (("angle", "Angle", "°", "{:+.1f}"),
                                      ("out_rpm", "Speed", "rpm", "{:+.1f}"),
                                      ("iq", "Current", "A", "{:+.2f}"),
                                      ("voltage", "Voltage", "V", "{:.1f}"),
                                      ("temp", "Motor", "°C", "{:.0f}"),
                                      ("board_temp", "Driver", "°C", "{:.0f}")):
            t = ValueTile(title, unit, fmt)
            t.set_value(None)
            t.setMinimumWidth(96)
            vf = QFont(MONO)
            vf.setPixelSize(18)
            vf.setBold(True)
            t._value.setFont(vf)
            self.tiles[key] = t
            row.addWidget(t, 1)
        self.fault_pill = Pill("faults —", "idle")
        self.brake_pill = Pill("brake —", "idle")
        self.status_pills.insertWidget(self.status_pills.count() - 1, self.fault_pill)
        self.status_pills.insertWidget(self.status_pills.count() - 1, self.brake_pill)
        v.addLayout(row)
        self.flags_card = QFrame()
        self.flags_card.setObjectName("flagsCard")
        self.flags_card.setStyleSheet(f"#flagsCard {{ background:{COLORS['panel']}; border:1px solid {COLORS['bad']};"
                                      f" border-radius:0; }}")
        h = QHBoxLayout(self.flags_card)
        h.setContentsMargins(12, 6, 12, 6)
        self.leds = LedPanel([(n, n) for n in ERROR_BITS.values()], columns=4)
        self.leds.set_unknown()
        h.addWidget(self.leds, 1)
        self.flags_card.setVisible(False)          # only shown while a fault is active
        v.addWidget(self.flags_card)
        return w

    @staticmethod
    def _section(title: str, body: QWidget, open_: bool = False) -> QWidget:
        """Collapsible section: a flat toggle header and a body that is hidden until opened."""
        from PySide6.QtWidgets import QToolButton
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(2)
        b = QToolButton()
        b.setText(title)
        b.setCheckable(True)
        b.setChecked(open_)
        b.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        b.setArrowType(Qt.ArrowType.DownArrow if open_ else Qt.ArrowType.RightArrow)
        b.setStyleSheet(f"QToolButton {{ border:none; color:{COLORS['muted']}; font-weight:bold; padding:4px 0; }}"
                        f"QToolButton:hover {{ color:{COLORS['text']}; }}")
        body.setVisible(open_)

        def toggled(on):
            body.setVisible(on)
            b.setArrowType(Qt.ArrowType.DownArrow if on else Qt.ArrowType.RightArrow)
        b.toggled.connect(toggled)
        v.addWidget(b)
        v.addWidget(body)
        return w

    # ---------- Drive tab
    def _build_run(self) -> QWidget:
        from PySide6.QtWidgets import QSplitter
        left_w = QWidget()
        left = QVBoxLayout(left_w)
        left.setContentsMargins(0, 0, 6, 0)
        left.setSpacing(6)

        drive = QGroupBox("Drive")
        v = QVBoxLayout(drive)
        v.setSpacing(8)
        seg = QHBoxLayout()
        seg.setSpacing(4)
        self.mode_group = QButtonGroup(self)
        checked = (f"QPushButton:checked {{ background:{COLORS['accent']}; color:white; "
                   f"border:1px solid {COLORS['accent']}; font-weight:bold; }}")
        for i, t in enumerate(("Speed", "Position", "Step", "Current")):
            b = QPushButton(t)
            b.setCheckable(True)
            b.setStyleSheet(checked)
            self.mode_group.addButton(b, i)
            seg.addWidget(b)
        self.mode_group.button(0).setChecked(True)
        v.addLayout(seg)

        def note(text: str) -> QLabel:
            n = QLabel(text)
            n.setWordWrap(True)
            n.setProperty("role", "muted")
            return n

        self.stack = QStackedWidget()
        p = QWidget()
        f = QFormLayout(p)
        f.setContentsMargins(0, 0, 0, 0)
        self.sp_rpm = self._dspin(-1000, 1000, 10, " rpm")
        f.addRow("Speed", self.sp_rpm)
        self.stack.addWidget(p)

        p = QWidget()
        f = QFormLayout(p)
        f.setContentsMargins(0, 0, 0, 0)
        self.sp_pos = self._dspin(-1e6, 1e6, 0, " °")
        self.sp_speed = self._dspin(0.1, 1000, 10, " rpm")
        f.addRow("Go to angle", self.sp_pos)
        self.lim_lbl_pos = note("")
        f.addRow(self.lim_lbl_pos)
        f.addRow("Speed", self.sp_speed)
        q = QHBoxLayout()
        for text, deg in (("0°", None), ("−90°", -90.0), ("+90°", 90.0), ("+360°", 360.0)):
            b = QPushButton(text)
            b.setToolTip("Go to 0°" if deg is None else f"Move by {deg:+g}°")
            b.clicked.connect(lambda _=False, d=deg: self._quick_move(d))
            self._quick_btns = getattr(self, "_quick_btns", []) + [b]
            q.addWidget(b)
        f.addRow("Quick", q)
        self.stack.addWidget(p)

        p = QWidget()
        f = QFormLayout(p)
        f.setContentsMargins(0, 0, 0, 0)
        self.sp_inc = self._dspin(-1e6, 1e6, 90, " °")
        self.sp_inc_speed = self._dspin(0.1, 1000, 10, " rpm")
        f.addRow("Move by", self.sp_inc)
        self.lim_lbl_inc = note("")
        f.addRow(self.lim_lbl_inc)
        f.addRow("Speed", self.sp_inc_speed)
        self.stack.addWidget(p)

        p = QWidget()
        f = QFormLayout(p)
        f.setContentsMargins(0, 0, 0, 0)
        self.sp_cur = self._dspin(-50, 50, 0.5, " A")
        f.addRow("Current", self.sp_cur)
        self.stack.addWidget(p)
        v.addWidget(self.stack)
        self.mode_group.idToggled.connect(self._mode_changed)
        self._mode_changed(0, True)

        row = QHBoxLayout()
        self.btn_run = QPushButton("▶  RUN")
        self.btn_stop = QPushButton("■  STOP")
        self.btn_off = QPushButton("⏻  OFF")
        for b, var, fn, tip in ((self.btn_run, "success", self._run, "F5"),
                                (self.btn_stop, "warning", self._stop, "F6 · 0x81 stop, holds"),
                                (self.btn_off, "danger", self._motor_off, "Esc · 0x80 motor off, shaft free")):
            b.setProperty("variant", var)
            b.setProperty("size", "big")
            b.setToolTip(tip)
            b.clicked.connect(fn)
            row.addWidget(b)
        v.addLayout(row)
        self.motion_hint = QLabel("")
        self.motion_hint.setWordWrap(True)
        v.addWidget(self.motion_hint)

        jog = QHBoxLayout()
        self.btn_jog_l = QPushButton("◀ jog")
        self.btn_jog_r = QPushButton("jog ▶")
        self.sp_jog = self._dspin(0.5, 60, 5, " rpm")
        self.btn_jog_l.pressed.connect(lambda: self._jog_start(-1))
        self.btn_jog_r.pressed.connect(lambda: self._jog_start(+1))
        for b in (self.btn_jog_l, self.btn_jog_r):
            b.released.connect(self._jog_stop)
            b.setToolTip("Hold to move, release to stop (max 30 s)")
        jog.addWidget(self.btn_jog_l, 1)
        jog.addWidget(self.sp_jog)
        jog.addWidget(self.btn_jog_r, 1)
        v.addLayout(jog)
        left.addWidget(drive)

        # --- folded sections
        body = QWidget()
        f = QFormLayout(body)
        self.sp_tq = QSpinBox()
        self.sp_tq.setRange(1, 255)
        self.sp_tq.setValue(30)
        self.sp_tq.setSuffix(" % rated")
        self.sp_auto = self._dspin(0, 3600, 10, " s")
        self.sp_cur_auto = self._dspin(0, 600, 3, " s")
        self.lim_rpm = self._dspin(0.1, 1000, 30, " rpm")
        self.lim_cur = self._dspin(0.1, 50, 3, " A")
        f.addRow("Torque limit (speed, jog)", self.sp_tq)
        f.addRow("Speed mode auto-stop", self.sp_auto)
        f.addRow("Current mode auto-off", self.sp_cur_auto)
        f.addRow("Max speed allowed", self.lim_rpm)
        f.addRow("Max current allowed", self.lim_cur)
        f.addRow(note("0 s = no auto-stop. Commands over the max are refused. Position modes have no torque "
                      "limit (stall current applies)."))
        body_limits = body
        body = QWidget()
        zf = QVBoxLayout(body)
        self.zero_lbl = note("Zero offset: — (press Read)")
        zf.addWidget(self.zero_lbl)
        zh = QHBoxLayout()
        zr = QPushButton("Read")
        zr.setToolTip("0x62: read the multi-turn zero offset")
        zr.clicked.connect(self._read_zero)
        self.btn_zero = QPushButton("Set zero here")
        self.btn_zero.setProperty("variant", "primary")
        self.btn_zero.setToolTip("0x80 off → 0x64 current position = 0 (ROM) → 0x76 reboot")
        self.btn_zero.clicked.connect(self._set_zero)
        self.btn_zero_undo = QPushButton("Undo / set offset…")
        self.btn_zero_undo.setToolTip("0x63: write an earlier zero offset back (ROM) and reboot")
        self.btn_zero_undo.clicked.connect(self._restore_zero)
        for b in (zr, self.btn_zero, self.btn_zero_undo):
            zh.addWidget(b)
        zf.addLayout(zh)
        zf.addWidget(note("Writes flash (limited write cycles: don't repeat it in a loop). The motor turns OFF "
                          "and reboots; afterwards this spot reads 0°. The old offset is saved, so Undo works."))
        left.addWidget(self._section("Zero position", body, open_=True))
        left.addWidget(self._section("Limits && auto-stop", body_limits))

        body = QWidget()
        f = QFormLayout(body)
        self.fs_comm = QSpinBox()
        self.fs_comm.setRange(0, 10000)
        self.fs_comm.setValue(500)
        self.fs_comm.setSuffix(" ms")
        self.fs_comm.setToolTip("0xB3: the motor itself cuts output if it hears nothing for this long "
                                "(app crash, cable pulled). 0 = off. Set while writes are allowed, reset to 0 after.")
        self.fs_faults = QCheckBox("on any fault flag")
        self.fs_faults.setChecked(True)
        self.fs_cur = self._dspin(0.1, 100, 5.0, " A")
        self.fs_temp = QSpinBox()
        self.fs_temp.setRange(30, 120)
        self.fs_temp.setValue(70)
        self.fs_temp.setSuffix(" °C")
        self.fs_lost = QCheckBox("when 3 polls in a row get no reply")
        self.fs_lost.setChecked(True)
        f.addRow("Motor watchdog (0xB3)", self.fs_comm)
        f.addRow("Motor OFF", self.fs_faults)
        f.addRow("Motor OFF above current", self.fs_cur)
        f.addRow("Motor OFF above temp", self.fs_temp)
        f.addRow("Motor OFF", self.fs_lost)
        f.addRow(note("Active while 'Allow writes / motion' is ticked. Unticking it turns a moved motor OFF "
                      "and switches the motor watchdog back off."))
        left.addWidget(self._section("Fail-safe", body))

        body = QWidget()
        bv = QVBoxLayout(body)
        self.preview = QLabel("")
        self.preview.setFont(MONO)
        self.preview.setWordWrap(True)
        self.preview.setProperty("role", "muted")
        self.preview.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        bv.addWidget(self.preview)
        left.addWidget(self._section("Command frame", body))
        for sp in (self.sp_rpm, self.sp_tq, self.sp_pos, self.sp_speed, self.sp_inc, self.sp_inc_speed, self.sp_cur):
            sp.valueChanged.connect(self._update_preview)

        body = QWidget()
        h = QHBoxLayout(body)
        for text, name, tip in (("Brake release", "brake_release", "0x77 (motors with a holding brake)"),
                                ("Brake lock", "brake_lock", "0x78"),
                                ("Reboot motor", "reboot", "0x76 system reset")):
            b = QPushButton(text)
            b.setToolTip(tip)
            b.clicked.connect(lambda _=False, n=name: self._motion_allowed() and self.submit(getattr(self.motor, n)))
            h.addWidget(b)
        left.addWidget(self._section("Brake / reboot", body))

        body = QWidget()
        f2 = QFormLayout(body)
        self.r_pos1, self.r_spd1, self.r_ms1 = (self._dspin(-1e6, 1e6, 0, " °"), self._dspin(0.1, 1000, 10, " rpm"),
                                                self._dspin(10, 1e6, 3000, " ms"))
        self.r_pos2, self.r_spd2, self.r_ms2 = (self._dspin(-1e6, 1e6, 90, " °"), self._dspin(0.1, 1000, 10, " rpm"),
                                                self._dspin(10, 1e6, 3000, " ms"))
        for lab, a, b, c in (("A", self.r_pos1, self.r_spd1, self.r_ms1), ("B", self.r_pos2, self.r_spd2, self.r_ms2)):
            hh = QHBoxLayout()
            for x in (a, b, c):
                hh.addWidget(x)
            f2.addRow(lab, hh)
        hh = QHBoxLayout()
        b1, b2 = QPushButton("Start"), QPushButton("Stop")
        b1.clicked.connect(self._recip_start)
        b2.clicked.connect(self._stop)
        self.btn_recip = b1
        hh.addWidget(b1)
        hh.addWidget(b2)
        f2.addRow(hh)
        left.addWidget(self._section("Back-and-forth test", body))
        left.addStretch(1)
        sc = self._scroll(left_w)
        sc.setMinimumWidth(300)

        right_w = QWidget()
        right = QVBoxLayout(right_w)
        right.setContentsMargins(6, 0, 0, 0)
        self.gauges = {}
        ctrl = QHBoxLayout()
        self.live = QCheckBox("Live")
        self.live.toggled.connect(self._live_toggled)
        self.live_ms = QSpinBox()
        self.live_ms.setRange(20, 5000)
        self.live_ms.setValue(100)
        self.live_ms.setSuffix(" ms")
        self.win_s = QSpinBox()
        self.win_s.setRange(5, 600)
        self.win_s.setValue(30)
        self.win_s.setSuffix(" s")
        clr = QPushButton("Clear")
        clr.clicked.connect(lambda: [d.clear() for d in self.hist.values()])
        for x in (self.live, self.live_ms, self.win_s, clr):
            ctrl.addWidget(x)
        ctrl.addStretch(1)
        right.addLayout(ctrl)
        try:
            import pyqtgraph as pg
            pg.setConfigOptions(antialias=True, background=COLORS["plot_bg"], foreground=COLORS["muted"])
            plots = pg.GraphicsLayoutWidget()
            self.curves = {}
            first = None
            for i, (k, t, unit) in enumerate((("angle", "Angle", "°"), ("out_rpm", "Speed", "rpm"),
                                              ("iq", "Current", "A"))):
                p = plots.addPlot(row=i, col=0, title=t)
                style_plot(p)
                p.getAxis("left").enableAutoSIPrefix(False)
                p.getAxis("left").setWidth(48)
                p.setLabel("left", unit)
                self.curves[k] = p.plot(pen=pg.mkPen(PLOT_COLORS[i], width=2))
                if first is None:
                    first = p
                else:
                    p.setXLink(first)
            p.setLabel("bottom", "time", "s")
            right.addWidget(plots, 1)
        except ImportError:
            self.curves = {}
            right.addWidget(QLabel("install python-pyqtgraph for live plots"), 1)

        split = QSplitter(Qt.Orientation.Horizontal)
        split.addWidget(sc)
        split.addWidget(right_w)
        split.setStretchFactor(0, 0)
        split.setStretchFactor(1, 1)
        split.setSizes([420, 800])
        split.setChildrenCollapsible(False)
        self.drive_split = split
        self._update_preview()
        return split

    @staticmethod
    def _dspin(lo, hi, val, suffix) -> QDoubleSpinBox:
        s = QDoubleSpinBox()
        s.setRange(lo, hi)
        s.setDecimals(2)
        s.setValue(val)
        s.setSuffix(suffix)
        s.setKeyboardTracking(False)
        return s

    # ---------- drive helpers
    def _ratio(self) -> float:
        return self.info.reduction_ratio if self.info and self.info.reduction_ratio else 1.0

    def _rated_current(self) -> float | None:
        return self.forms["motor"].read_values.get("rated_current") if "motor" in self.forms else None

    def _kt(self) -> float | None:
        return self.forms["planning"].read_values.get("kt_out") if "planning" in self.forms else None

    def _mode_changed(self, i: int, on: bool) -> None:
        if on:
            for k in range(self.stack.count()):
                self.stack.widget(k).setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Preferred
                                                   if k == i else QSizePolicy.Policy.Ignored)
            self.stack.setCurrentIndex(i)
            self.stack.adjustSize()
            self._update_preview()

    def _frame_for(self, i: int) -> tuple[bytes, str]:
        """The exact frame RUN sends (same arithmetic as Motor.run_*), plus a plain-units description."""
        r = self._ratio()
        if i == 0:
            rpm, tq = self.sp_rpm.value(), self.sp_tq.value()
            d = bytes([0xA2, tq, 0, 0]) + struct.pack("<i", int(round(600 * (rpm * r) / r)))
            rc = self._rated_current()
            return d, (f"speed {rpm:+.2f} rpm = {rpm * 6:+.1f} °/s output, torque ≤ {tq} % rated"
                       + (f" ({tq / 100 * rc:.2f} A)" if rc else ""))
        if i in (1, 2):
            deg = self.sp_pos.value() if i == 1 else self.sp_inc.value()
            rpm = self.sp_speed.value() if i == 1 else self.sp_inc_speed.value()
            spd = max(0, min(0xFFFF, int(round(6 * (rpm * r) / r))))
            d = bytes([0xA4 if i == 1 else 0xA8, 0]) + struct.pack("<H", spd) + struct.pack("<i", int(round(100 * deg)))
            return d, f"{'go to' if i == 1 else 'move by'} {deg:+.2f}° at ≤ {spd} °/s output"
        a = self.sp_cur.value()
        d = bytes([0xA1, 0, 0, 0]) + struct.pack("<h", max(-32768, min(32767, int(round(100 * a))))) + b"\0\0"
        kt = self._kt()
        return d, f"Iq {a:+.2f} A" + (f" ≈ {a * kt:+.2f} Nm output" if kt else "")

    def _update_preview(self, *_) -> None:
        if not hasattr(self, "preview") or not hasattr(self, "mode_group"):
            return
        d, text = self._frame_for(self.mode_group.checkedId())
        mid = self.motor.motor_id if self.motor else self.mid.value()
        self.preview.setText(f"TX 0x{0x140 + mid:03X}  {d.hex(' ')}\n{text}")
        lim = self._pos_limits()
        t = (f"Motor travel limit {lim[0]:+g}° … {lim[1]:+g}° (Parameters → Planning). Targets outside are "
             f"clamped by the motor, so this GUI refuses them.") if lim else "Motor travel limit: not set (0/0)."
        for lab in (getattr(self, "lim_lbl_pos", None), getattr(self, "lim_lbl_inc", None)):
            if lab is not None:
                lab.setText(t)

    def _update_motion_enabled(self) -> None:
        if not hasattr(self, "btn_run"):
            return
        on = self.motor is not None
        ok = on and not self.motor.link.read_only
        for b in (self.btn_run, self.btn_jog_l, self.btn_jog_r, self.btn_recip, self.btn_zero, self.btn_zero_undo,
                  *getattr(self, "_quick_btns", [])):
            b.setEnabled(ok)
        self.btn_stop.setEnabled(on)
        self.btn_off.setEnabled(on)
        if not on:
            text, col = "Not connected.", COLORS["muted"]
        elif not ok:
            text, col = "Locked. Tick 'Allow writes / motion' at the top to run.", COLORS["warn"]
        else:
            text, col = "Ready. Esc = motor off.", COLORS["ok"]
        self.motion_hint.setText(text)
        self.motion_hint.setStyleSheet(f"color:{col}")

    def _motion_allowed(self) -> bool:
        if not self._need_motor():
            return False
        if self.motor.link.read_only:
            self.error("Read-only mode: tick 'Allow writes / motion' in the top bar first.")
            return False
        return True

    def _pos_limits(self) -> tuple[float, float] | None:
        pv = self.forms["planning"].read_values if "planning" in self.forms else {}
        hi, lo = pv.get("max_pos_angle"), pv.get("min_neg_angle")
        if not hi and not lo:
            return None
        return -abs(lo or 0.0), abs(hi or 0.0)

    def _check_target(self, target: float | None) -> bool:
        lim = self._pos_limits()
        if target is None or lim is None or lim[0] - 0.01 <= target <= lim[1] + 0.01:
            return True
        self.error(f"Target {target:+.1f}° is outside this motor's travel limit ({lim[0]:+g}° … {lim[1]:+g}°).\n"
                   f"The motor would stop at the limit. To allow more travel, change 'Max Positive / Min Negative "
                   f"Position' in Parameters → Planning (saved to flash).")
        return False

    def _current_angle(self) -> float | None:
        return self.last_status.angle if self.last_status is not None else None

    def _trip(self, reason: str) -> None:
        if self._tripped:
            return
        self._tripped = True
        self._motor_off()
        self.banner.setText(f"FAIL-SAFE: motor turned OFF ({reason}). Fix the cause, then RUN again.")
        self.banner.setVisible(True)
        self.log(f"FAIL-SAFE TRIP: {reason}")

    def _clear_trip(self) -> None:
        self._tripped = False
        self.banner.setVisible(False)

    def _armed(self) -> bool:
        return self.motor is not None and not self.motor.link.read_only

    def _arm(self) -> None:
        if not self._armed():
            return
        ms = self.fs_comm.value()
        if ms:
            self.submit(self.motor.set_comm_timeout, ms,
                        ok=lambda _: self.log(f"motor watchdog 0xB3 on: output cut after {ms} ms without CAN"))
            self.hb_timer.start(max(40, min(200, ms // 4)))

    def _disarm(self, then=None) -> None:
        """Motor OFF if we moved it, motor watchdog back to 0 (factory), then read-only."""
        self.hb_timer.stop()
        self.autostop_timer.stop()
        self.recip_timer.stop()
        self._jog_halt()
        m, moved = self.motor, self._moved
        if m is None:
            return

        def do():
            if moved:
                m.motor_off()
            if self.fs_comm.value():
                m.set_comm_timeout(0)
            m.link.read_only = True

        def ok(_):
            self._moved = False
            self.log("writes off: " + ("motor OFF, " if moved else "") + "watchdog off, read-only")
            self._update_motion_enabled()
            if then:
                then()
        self.submit(do, ok=ok)

    def _heartbeat(self) -> None:
        """Keeps the motor watchdog fed (and detects a dead link) even when the live view is off."""
        if not self._armed() or self._hb_busy or time.monotonic() - self._last_ok < self.hb_timer.interval() / 1000:
            return
        self._hb_busy = True

        def ok(_):
            self._hb_busy = False
            self._comm_ok()

        def err(msg):
            self._hb_busy = False
            self._comm_fail(msg)
        self.submit(self.motor.status1, ok=ok, err=err)

    def _comm_ok(self) -> None:
        self._fails = 0
        self._last_ok = time.monotonic()

    def _comm_fail(self, msg: str) -> None:
        self._fails += 1
        self.statusBar().showMessage(f"no reply ({self._fails}): {msg}", 3000)
        if self._fails >= 3 and self._armed() and self.fs_lost.isChecked() and self._moved:
            self._trip("communication lost")

    def _check_speed(self, rpm: float) -> bool:
        if abs(rpm) > self.lim_rpm.value():
            self.error(f"{abs(rpm):g} rpm is above the GUI safety limit ({self.lim_rpm.value():g} rpm).")
            return False
        return True

    def _run(self) -> None:
        if not self._motion_allowed():
            return
        m, r, i = self.motor, self._ratio(), self.mode_group.checkedId()
        d, text = self._frame_for(i)
        if i == 1 and not self._check_target(self.sp_pos.value()):
            return
        if i == 2 and self._current_angle() is not None and \
                not self._check_target(self._current_angle() + self.sp_inc.value()):
            return
        self._clear_trip()
        self.autostop_timer.stop()
        if i == 0:
            rpm = self.sp_rpm.value()
            if not self._check_speed(rpm):
                return
            self.submit(m.run_speed, rpm * r, max_torque_pct=self.sp_tq.value())
            self._autostop_kind = "stop"
            if self.sp_auto.value() > 0:
                self.autostop_timer.start(int(self.sp_auto.value() * 1000))
        elif i in (1, 2):
            rpm = self.sp_speed.value() if i == 1 else self.sp_inc_speed.value()
            if not self._check_speed(rpm):
                return
            deg = self.sp_pos.value() if i == 1 else self.sp_inc.value()
            self.submit(m.run_position if i == 1 else m.run_increment, deg, rpm * r)
        else:
            a = self.sp_cur.value()
            if abs(a) > self.lim_cur.value():
                self.error(f"{abs(a):g} A is above the GUI current limit ({self.lim_cur.value():g} A).")
                return
            self.submit(m.run_current, a)
            self._autostop_kind = "off"
            if self.sp_cur_auto.value() > 0:
                self.autostop_timer.start(int(self.sp_cur_auto.value() * 1000))
        self._moved = True
        self.log(f"RUN {('speed', 'position', 'increment', 'current')[i]}: {text}   [{d.hex(' ')}]")
        if not self.live.isChecked():
            self.live.setChecked(True)

    def _quick_move(self, deg) -> None:
        if deg is None:
            self.sp_pos.setValue(0.0)
            self.mode_group.button(1).setChecked(True)
        else:
            self.sp_inc.setValue(deg)
            self.mode_group.button(2).setChecked(True)
        self._run()

    def _autostop(self) -> None:
        if not self.motor:
            return
        if getattr(self, "_autostop_kind", "stop") == "off":
            self.submit(self.motor.motor_off)
            self.log("auto-stop: MOTOR OFF (0x80)")
        else:
            self.submit(self.motor.stop)
            self.log("auto-stop: STOP (0x81)")

    def _stop(self) -> None:
        self.autostop_timer.stop()
        self.recip_timer.stop()
        self._jog_halt()
        if self.motor:
            self.submit(self.motor.stop)
            self.log("STOP (0x81)")

    def _motor_off(self) -> None:
        self.autostop_timer.stop()
        self.recip_timer.stop()
        self._jog_halt()
        if self.motor:
            self.submit(self.motor.motor_off)
            self.log("MOTOR OFF (0x80)")

    # dead-man jog: speed command re-sent every 100 ms while the button is held
    def _jog_start(self, direction: int) -> None:
        if not self._motion_allowed() or not self._check_speed(self.sp_jog.value()):
            return
        self._clear_trip()
        self._jog_dir, self._jog_t0, self._jog_busy = direction, time.monotonic(), False
        self._moved = True
        self._jog_send()
        self.jog_timer.start()
        if not self.live.isChecked():
            self.live.setChecked(True)

    def _jog_send(self) -> None:
        if not self.motor or not self._jog_dir:
            return
        if time.monotonic() - self._jog_t0 > 30:
            self._jog_stop()
            self.log("jog: 30 s limit reached, stopped")
            return
        if self._jog_busy:
            return
        self._jog_busy = True

        def done(_=None):
            self._jog_busy = False

        def failed(msg):
            done()
            self._jog_stop()
            self.error(msg)
        self.submit(self.motor.run_speed, self._jog_dir * self.sp_jog.value() * self._ratio(),
                    max_torque_pct=self.sp_tq.value(), ok=done, err=failed)

    def _jog_halt(self) -> int:
        was, self._jog_dir = self._jog_dir, 0
        self.jog_timer.stop()
        return was

    def _jog_stop(self) -> None:
        if self._jog_halt() and self.motor:
            self.submit(self.motor.stop)

    def _recip_start(self) -> None:
        if not self._motion_allowed():
            return
        if not (self._check_speed(self.r_spd1.value()) and self._check_speed(self.r_spd2.value())):
            return
        if not (self._check_target(self.r_pos1.value()) and self._check_target(self.r_pos2.value())):
            return
        self._clear_trip()
        self._recip_phase = 0
        self._moved = True
        self._recip_step()
        if not self.live.isChecked():
            self.live.setChecked(True)

    def _recip_step(self) -> None:
        if not self.motor:
            return
        a = self._recip_phase % 2 == 0
        pos, spd, ms = (self.r_pos1, self.r_spd1, self.r_ms1) if a else (self.r_pos2, self.r_spd2, self.r_ms2)
        self.submit(self.motor.run_position, pos.value(), spd.value() * self._ratio())
        self.recip_timer.start(int(ms.value()))
        self._recip_phase += 1

    def _recip_stop(self) -> None:
        self.recip_timer.stop()

    # ---------- live status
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
            self._poll_times.append(time.monotonic())
            self._comm_ok()
            self._show_status(s)

        def err(msg):
            self._live_busy = False
            self._comm_fail(msg)
        self.submit(self.motor.live, ok=ok, err=err)

    def _show_status(self, s: Status) -> None:
        self.last_status = s
        r, kt = self._ratio(), self._kt()
        out_rpm = s.value_2b / r if s.value_2b is not None else None
        torque = s.value_2a * kt if s.value_2a is not None and kt else None
        T = self.tiles
        T["angle"].set_value(s.angle)
        T["angle"].set_sub(f"{s.angle / 360:+.2f} turns" if s.angle is not None else "")
        lim = self.lim_rpm.value()
        T["out_rpm"].set_value(out_rpm, "warn" if out_rpm is not None and abs(out_rpm) > 0.9 * lim else "normal")
        T["out_rpm"].set_sub(f"rotor {s.value_2b:+.0f}" if s.value_2b is not None else "")
        rc = self._rated_current()
        iq_state = "normal"
        if s.value_2a is not None and rc:
            iq_state = "bad" if abs(s.value_2a) > rc else "warn" if abs(s.value_2a) > 0.5 * rc else "normal"
        T["iq"].set_value(s.value_2a, iq_state)
        T["iq"].set_sub(f"≈ {torque:+.2f} Nm" if torque is not None else "")
        pv = self.forms["protection"].read_values if "protection" in self.forms else {}
        lo, hi = pv.get("low_voltage"), pv.get("over_voltage")
        v = s.voltage
        vstate = "normal"
        if v is not None and lo and hi:
            vstate = "bad" if v <= lo or v >= hi else "warn" if v < lo + 1 or v > hi - 3 else "ok"
        T["voltage"].set_value(v, vstate)
        T["voltage"].set_sub(f"{lo:g}–{hi:g} V" if lo and hi else "")
        for k in ("temp", "board_temp"):
            t = getattr(s, k)
            T[k].set_value(t, "idle" if t is None else "bad" if t >= 90 else "warn" if t >= 70 else "ok")
        self.leds.set_active(set(s.errors))
        self.flags_card.setVisible(bool(s.errors))
        if self._armed() and self._moved and not self._tripped:
            if self.fs_faults.isChecked() and s.errors:
                self._trip("fault: " + ", ".join(s.errors))
            elif s.value_2a is not None and abs(s.value_2a) > self.fs_cur.value():
                self._trip(f"current {s.value_2a:+.2f} A > {self.fs_cur.value():g} A")
            elif max(s.temp or 0, s.board_temp or 0) >= self.fs_temp.value():
                self._trip(f"temperature {max(s.temp or 0, s.board_temp or 0)} °C ≥ {self.fs_temp.value()} °C")
        self.fault_pill.set_state(f"{len(s.errors)} fault" + ("s" if len(s.errors) > 1 else "") if s.errors
                                  else "no faults", "bad" if s.errors else "ok")
        self.fault_pill.setToolTip("\n".join(s.errors) or "0x9A error state = 0")
        if s.brake_released is None:
            self.brake_pill.set_state("brake —", "idle")
        else:
            self.brake_pill.set_state("brake released" if s.brake_released else "brake off",
                                      "warn" if s.brake_released else "idle")
            self.brake_pill.setToolTip("0x9A DATA[3]: 1 = brake released, 0 = locked or no brake fitted")
        H = self.hist
        H["t"].append(s.t)
        H["angle"].append(s.angle or 0.0)
        H["out_rpm"].append(out_rpm or 0.0)
        H["iq"].append(s.value_2a or 0.0)
        if self.curves and H["t"]:
            t0 = H["t"][-1]
            xs = [t - t0 for t in H["t"]]
            n = next((i for i, x in enumerate(xs) if x >= -self.win_s.value()), 0)
            for k, c in self.curves.items():
                c.setData(xs[n:], list(H[k])[n:])
        pt = self._poll_times
        if len(pt) > 1:
            hz = (len(pt) - 1) / max(1e-6, pt[-1] - pt[0])
            self.sb_rate.setText(f"live {hz:4.1f} Hz · 4 frames/poll · ID {self.motor.motor_id if self.motor else '-'}")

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

    def resizeEvent(self, ev) -> None:  # noqa: N802 - Qt API
        super().resizeEvent(ev)
        sp = getattr(self, "drive_split", None)
        if sp is not None:                      # narrow window: plots go below the controls
            narrow = self.width() < 1000
            o = Qt.Orientation.Vertical if narrow else Qt.Orientation.Horizontal
            if sp.orientation() != o:
                sp.setOrientation(o)
                sp.setSizes([330, 600] if narrow else [440, 900])

    def _build_theme_menu(self) -> None:
        from PySide6.QtGui import QActionGroup
        sub = self.menuBar().addMenu("&View").addMenu("&Theme")
        group = QActionGroup(self)
        for name, label in (("solidworks", "SolidWorks"), ("matlab", "MATLAB")):
            act = sub.addAction(label)
            act.setCheckable(True)
            act.setChecked(name == THEME_NAME)
            group.addAction(act)
            act.triggered.connect(lambda _=False, n=name: self._switch_theme(n))

    def _switch_theme(self, name: str) -> None:
        """Save the theme and restart. close() runs closeEvent, which turns the motor off and closes the link."""
        if name == THEME_NAME:
            return
        save_theme(name)
        import subprocess
        self.close()
        subprocess.Popen([sys.executable] + sys.orig_argv[1:], start_new_session=True)
        QApplication.quit()

    def closeEvent(self, ev) -> None:  # noqa: N802 - Qt API
        self.live_timer.stop()
        self.recip_timer.stop()
        self.autostop_timer.stop()
        self.jog_timer.stop()
        if self.motor:
            try:
                self.hb_timer.stop()
                if self._moved:          # never leave a motor running behind a closed window
                    self.motor.motor_off()
                if not self.motor.link.read_only and self.fs_comm.value():
                    self.motor.set_comm_timeout(0)
                self.motor.link.close()
            except Exception:  # noqa: BLE001
                pass
        self.pool.waitForDone(2000)
        super().closeEvent(ev)


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv if argv is None else argv
    app = QApplication(argv)
    app.setApplicationName("rmdsetup")
    apply_theme(app)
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
