"""Light engineering-workbench theme (CAD / MATLAB style) for the rmdsetup GUI.

Public API:
    COLORS        base palette (dict of hex strings)
    PLOT_COLORS   six line colors that read well on a white plot
    apply_theme   Fusion style + light QPalette + application QSS
    style_plot    restyle a pyqtgraph PlotItem (no-op if pyqtgraph is missing)
"""
from __future__ import annotations

from string import Template
from typing import TYPE_CHECKING

if TYPE_CHECKING:  # pragma: no cover
    from PySide6.QtWidgets import QApplication

COLORS: dict[str, str] = {
    "bg": "#dfe3e8",        # window / workspace gray
    "panel": "#f6f7f9",     # panel body
    "panel_alt": "#e9ecf0",  # buttons, table headers
    "border": "#a9b1bc",
    "text": "#1b232d",
    "muted": "#5a6573",
    "accent": "#0b63c5",
    "ok": "#1b8a4b",
    "warn": "#b85f00",
    "bad": "#c1272d",
    "info": "#0b63c5",
    "plot_bg": "#ffffff",
    "header": "#cfd5dc",    # panel header bands, tab bar
}

PLOT_COLORS: list[str] = [
    "#0b63c5",  # blue
    "#1b8a4b",  # green
    "#d9730d",  # orange
    "#c1272d",  # red
    "#7040c8",  # violet
    "#0e7490",  # teal
]

# Literal values used by the stylesheet only (not part of the public palette).
_INPUT_BG = "#ffffff"
_CODE_BG = "#ffffff"
_WHITE = "#ffffff"
_INK_OK = "#ffffff"
_INK_WARN = "#ffffff"
_MONO = '"JetBrains Mono","DejaVu Sans Mono",monospace'

_QSS = Template("""
QMainWindow, QDialog, QMessageBox { background: $bg; }
QWidget { color: $text; }
QToolTip { background: $text; color: $white; border: 1px solid $text; padding: 3px 6px; }

/* ---- panels: bordered body, tab-style header band ----------------------- */
QGroupBox {
    background: $panel;
    border: 1px solid $border;
    border-radius: 0;
    margin-top: 20px;
    padding: 4px 6px 4px 6px;
}
QGroupBox::title {
    subcontrol-origin: margin;
    subcontrol-position: top left;
    left: -1px;
    padding: 2px 10px;
    background: $header;
    color: $text;
    border: 1px solid $border;
    font-weight: bold;
}

/* ---- tabs: command-manager style ---------------------------------------- */
QTabWidget::pane { border: 1px solid $border; border-top: 1px solid $border; background: $bg; top: -1px; }
QTabBar { background: transparent; }
QTabBar::tab {
    background: $header;
    color: $muted;
    border: 1px solid $border;
    border-bottom: none;
    border-top: 2px solid $header;
    padding: 4px 16px;
    margin-right: -1px;
    font-weight: bold;
}
QTabBar::tab:selected { background: $panel; color: $text; border-top: 2px solid $accent; }
QTabBar::tab:hover:!selected { background: $panel_alt; color: $text; }

/* ---- buttons -------------------------------------------------------------- */
QPushButton {
    background: $panel_alt;
    color: $text;
    border: 1px solid $border;
    border-radius: 2px;
    padding: 2px 12px;
    min-height: 18px;
}
QPushButton:hover { background: $white; border: 1px solid $accent; }
QPushButton:pressed { background: $border; }
QPushButton:disabled { background: $bg; color: $muted; border: 1px solid $border; }
QPushButton:checked { background: $accent; color: $white; border: 1px solid $accent_lo; font-weight: bold; }

QPushButton[variant="primary"] { background: $accent; color: $white; border: 1px solid $accent_lo; font-weight: bold; }
QPushButton[variant="primary"]:hover { background: $accent_hi; }
QPushButton[variant="primary"]:pressed { background: $accent_lo; }
QPushButton[variant="primary"]:disabled { background: $bg; color: $muted; border: 1px solid $border; }

QPushButton[variant="success"] { background: $ok; color: $ink_ok; border: 1px solid $ok_lo; font-weight: bold; }
QPushButton[variant="success"]:hover { background: $ok_hi; }
QPushButton[variant="success"]:pressed { background: $ok_lo; }
QPushButton[variant="success"]:disabled { background: $bg; color: $muted; border: 1px solid $border; }

QPushButton[variant="danger"] { background: $bad; color: $white; border: 1px solid $bad_lo; font-weight: bold; }
QPushButton[variant="danger"]:hover { background: $bad_hi; }
QPushButton[variant="danger"]:pressed { background: $bad_lo; }
QPushButton[variant="danger"]:disabled { background: $bg; color: $muted; border: 1px solid $border; }

QPushButton[variant="warning"] { background: $warn; color: $ink_warn; border: 1px solid $warn_lo; font-weight: bold; }
QPushButton[variant="warning"]:hover { background: $warn_hi; }
QPushButton[variant="warning"]:pressed { background: $warn_lo; }
QPushButton[variant="warning"]:disabled { background: $bg; color: $muted; border: 1px solid $border; }

QPushButton[variant="ghost"] { background: transparent; border: 1px solid transparent; }
QPushButton[variant="ghost"]:hover { background: $panel_alt; border: 1px solid $border; }
QPushButton[variant="ghost"]:disabled { background: transparent; color: $muted; border: 1px solid transparent; }

QPushButton[size="big"] { min-height: 40px; font-size: 14px; font-weight: bold; padding: 6px 20px; border-radius: 2px; }

/* ---- inputs ---------------------------------------------------------------- */
QLineEdit, QSpinBox, QDoubleSpinBox, QComboBox {
    background: $input_bg;
    color: $text;
    border: 1px solid $border;
    border-radius: 0;
    padding: 1px 6px;
    min-height: 18px;
    selection-background-color: $accent;
    selection-color: $white;
}
QLineEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus, QComboBox:focus { border: 1px solid $accent; }
QLineEdit:disabled, QSpinBox:disabled, QDoubleSpinBox:disabled, QComboBox:disabled { background: $panel_alt; color: $muted; }
QLineEdit:read-only { background: $panel_alt; }
QComboBox::drop-down { border: none; border-left: 1px solid $border; width: 18px; }
QComboBox::down-arrow { width: 0; height: 0; border-left: 4px solid transparent;
    border-right: 4px solid transparent; border-top: 5px solid $muted; }
QComboBox QAbstractItemView { background: $white; color: $text; border: 1px solid $border;
    selection-background-color: $accent; selection-color: $white; outline: 0; }
QAbstractSpinBox::up-button, QAbstractSpinBox::down-button {
    subcontrol-origin: border; width: 16px; background: $panel_alt; border-left: 1px solid $border; }
QAbstractSpinBox::up-button { subcontrol-position: top right; }
QAbstractSpinBox::down-button { subcontrol-position: bottom right; }
QAbstractSpinBox::up-button:hover, QAbstractSpinBox::down-button:hover { background: $border; }
QAbstractSpinBox::up-arrow { width: 0; height: 0; border-left: 4px solid transparent;
    border-right: 4px solid transparent; border-bottom: 5px solid $muted; }
QAbstractSpinBox::down-arrow { width: 0; height: 0; border-left: 4px solid transparent;
    border-right: 4px solid transparent; border-top: 5px solid $muted; }

QCheckBox { spacing: 6px; color: $text; }
QCheckBox::indicator { width: 14px; height: 14px; border-radius: 0; border: 1px solid $border; background: $input_bg; }
QCheckBox::indicator:checked { background: $accent; border: 1px solid $accent_lo; }
QCheckBox:disabled { color: $muted; }

/* ---- tables ----------------------------------------------------------------- */
QTableWidget, QTableView {
    background: $input_bg;
    alternate-background-color: $panel;
    color: $text;
    border: 1px solid $border;
    border-radius: 0;
    gridline-color: $panel_alt;
    selection-background-color: $accent;
    selection-color: $white;
    outline: 0;
}
QHeaderView::section {
    background: $header;
    color: $text;
    border: none;
    border-right: 1px solid $border;
    border-bottom: 1px solid $border;
    padding: 3px 6px;
    font-weight: bold;
}
QTableCornerButton::section { background: $header; border: none; border-bottom: 1px solid $border; }

/* ---- console / log ----------------------------------------------------------- */
QPlainTextEdit, QTextEdit {
    background: $code_bg;
    color: $text;
    border: 1px solid $border;
    border-radius: 0;
    padding: 4px;
    font-family: $mono;
    font-size: 12px;
    selection-background-color: $accent;
    selection-color: $white;
}

QProgressBar { background: $input_bg; color: $text; border: 1px solid $border; border-radius: 0; text-align: center; }
QProgressBar::chunk { background: $accent; }

/* ---- scroll ------------------------------------------------------------------ */
QScrollArea { background: transparent; border: none; }
QScrollArea QWidget#qt_scrollarea_viewport { background: transparent; border: none; }
QScrollBar:vertical { background: $panel_alt; width: 12px; margin: 0; border-left: 1px solid $border; }
QScrollBar:horizontal { background: $panel_alt; height: 12px; margin: 0; border-top: 1px solid $border; }
QScrollBar::handle:vertical { background: $border; min-height: 28px; margin: 1px; }
QScrollBar::handle:horizontal { background: $border; min-width: 28px; margin: 1px; }
QScrollBar::handle:vertical:hover, QScrollBar::handle:horizontal:hover { background: $muted; }
QScrollBar::add-line, QScrollBar::sub-line { width: 0; height: 0; border: none; background: none; }
QScrollBar::add-page, QScrollBar::sub-page { background: transparent; }

/* ---- status bar --------------------------------------------------------------- */
QStatusBar { background: $header; color: $text; border-top: 1px solid $border; }
QStatusBar::item { border: none; }

/* ---- frames and labels -------------------------------------------------------- */
QFrame[role="card"] { background: $panel; border: 1px solid $border; border-radius: 0; }
QLabel[role="muted"] { color: $muted; }
QLabel[role="h1"] { font-size: 16px; font-weight: bold; color: $text; }
QLabel[role="h2"] { font-size: 13px; font-weight: bold; color: $text; }
QLabel[role="value"] { font-family: $mono; font-size: 20px; font-weight: bold; color: $text; }
""")



def _mix(hex_color: str, other: str, t: float) -> str:
    """Linear blend of two #rrggbb colors; t=0 gives hex_color, t=1 gives other."""
    a = [int(hex_color[i:i + 2], 16) for i in (1, 3, 5)]
    b = [int(other[i:i + 2], 16) for i in (1, 3, 5)]
    return "#" + "".join(f"{round(x + (y - x) * t):02x}" for x, y in zip(a, b))


def _tokens() -> dict[str, str]:
    """Palette plus derived shades and literal stylesheet values, for Template."""
    t = dict(COLORS)
    for name in ("accent", "ok", "warn", "bad", "panel_alt"):
        t[f"{name}_hi"] = _mix(COLORS[name], "#ffffff", 0.15)
        t[f"{name}_lo"] = _mix(COLORS[name], "#000000", 0.25)
    t["input_bg"] = _INPUT_BG
    t["code_bg"] = _CODE_BG
    t["white"] = _WHITE
    t["ink_ok"] = _INK_OK
    t["ink_warn"] = _INK_WARN
    t["mono"] = _MONO
    return t


def build_qss() -> str:
    """Return the application stylesheet built from COLORS."""
    return _QSS.substitute(_tokens())


def apply_theme(app: "QApplication") -> None:
    """Apply Fusion style, light engineering palette and stylesheet to the application."""
    from PySide6.QtGui import QColor, QFont, QPalette

    f = app.font()
    f.setPixelSize(12)
    app.setFont(f)

    c = COLORS
    pal = QPalette()
    pal.setColor(QPalette.ColorRole.Window, QColor(c["bg"]))
    pal.setColor(QPalette.ColorRole.WindowText, QColor(c["text"]))
    pal.setColor(QPalette.ColorRole.Base, QColor(_INPUT_BG))
    pal.setColor(QPalette.ColorRole.AlternateBase, QColor(c["panel"]))
    pal.setColor(QPalette.ColorRole.ToolTipBase, QColor(c["text"]))
    pal.setColor(QPalette.ColorRole.ToolTipText, QColor(_WHITE))
    pal.setColor(QPalette.ColorRole.Text, QColor(c["text"]))
    pal.setColor(QPalette.ColorRole.PlaceholderText, QColor(c["muted"]))
    pal.setColor(QPalette.ColorRole.Button, QColor(c["panel_alt"]))
    pal.setColor(QPalette.ColorRole.ButtonText, QColor(c["text"]))
    pal.setColor(QPalette.ColorRole.BrightText, QColor(c["bad"]))
    pal.setColor(QPalette.ColorRole.Link, QColor(c["accent"]))
    pal.setColor(QPalette.ColorRole.Highlight, QColor(c["accent"]))
    pal.setColor(QPalette.ColorRole.HighlightedText, QColor(_WHITE))
    for role in (QPalette.ColorRole.Text, QPalette.ColorRole.ButtonText,
                 QPalette.ColorRole.WindowText):
        pal.setColor(QPalette.ColorGroup.Disabled, role, QColor(c["muted"]))

    app.setStyle("Fusion")
    app.setPalette(pal)
    app.setStyleSheet(build_qss())


def style_plot(plot_item) -> None:
    """Restyle a pyqtgraph PlotItem for the light theme. No-op without pyqtgraph."""
    try:
        import pyqtgraph as pg  # noqa: F401
    except ImportError:
        return

    muted = COLORS["muted"]
    text = COLORS["text"]

    for side in ("left", "bottom", "right", "top"):
        axis = plot_item.getAxis(side)
        axis.setPen(muted)
        if hasattr(axis, "setTextPen"):
            axis.setTextPen(muted)
        label = getattr(axis, "labelText", "")
        if label:
            units = getattr(axis, "labelUnits", "") or None
            axis.setLabel(text=label, units=units, color=muted)

    plot_item.showGrid(x=True, y=True, alpha=0.3)

    title_label = getattr(plot_item, "titleLabel", None)
    title = getattr(title_label, "text", "") if title_label is not None else ""
    if title:
        plot_item.setTitle(title, color=text)
