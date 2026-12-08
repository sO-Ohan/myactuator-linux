"""Dark engineering-tool theme for the rmdsetup GUI.

Public API:
    COLORS        base palette (dict of hex strings)
    PLOT_COLORS   six line colors that read well on the dark background
    apply_theme   Fusion style + dark QPalette + application QSS
    style_plot    restyle a pyqtgraph PlotItem (no-op if pyqtgraph is missing)
"""
from __future__ import annotations

from string import Template
from typing import TYPE_CHECKING

if TYPE_CHECKING:  # pragma: no cover
    from PySide6.QtWidgets import QApplication

COLORS: dict[str, str] = {
    "bg": "#14171c",
    "panel": "#1b2027",
    "panel_alt": "#222833",
    "border": "#2d3542",
    "text": "#e6e9ef",
    "muted": "#8b95a5",
    "accent": "#3d8bfd",
    "ok": "#2fbf71",
    "warn": "#f0a020",
    "bad": "#e5484d",
    "info": "#3d8bfd",
}

PLOT_COLORS: list[str] = [
    "#3d8bfd",  # blue
    "#2fbf71",  # green
    "#f0a020",  # amber
    "#e5484d",  # red
    "#a371f7",  # violet
    "#22d3ee",  # cyan
]

# Literal values used by the stylesheet only (not part of the public palette).
_INPUT_BG = "#10141a"
_CODE_BG = "#0d1015"
_WHITE = "#ffffff"
_INK_OK = "#0b1a10"
_INK_WARN = "#1a1205"
_MONO = '"JetBrains Mono","DejaVu Sans Mono",monospace'

_QSS = Template("""
QAbstractSpinBox::up-button, QAbstractSpinBox::down-button {
    subcontrol-origin: border;
    width: 16px;
    background: $panel_alt;
    border-left: 1px solid $border;
}
QAbstractSpinBox::up-button { subcontrol-position: top right; border-top-right-radius: 6px; }
QAbstractSpinBox::down-button { subcontrol-position: bottom right; border-bottom-right-radius: 6px; }
QAbstractSpinBox::up-button:hover, QAbstractSpinBox::down-button:hover { background: $border; }
QAbstractSpinBox::up-arrow { width: 0; height: 0; border-left: 4px solid transparent;
    border-right: 4px solid transparent; border-bottom: 5px solid $muted; }
QAbstractSpinBox::down-arrow { width: 0; height: 0; border-left: 4px solid transparent;
    border-right: 4px solid transparent; border-top: 5px solid $muted; }
QMainWindow, QDialog, QMessageBox {
    background: $bg;
}
QWidget {
    color: $text;
}
QToolTip {
    background: $panel_alt;
    color: $text;
    border: 1px solid $border;
    padding: 4px 6px;
}

/* ---- group box as card -------------------------------------------- */
QGroupBox {
    background: $panel;
    border: 1px solid $border;
    border-radius: 8px;
    margin-top: 14px;
    padding: 10px;
}
QGroupBox::title {
    subcontrol-origin: margin;
    subcontrol-position: top left;
    left: 10px;
    padding: 0 4px;
    background: $panel;
    color: $text;
    font-weight: bold;
}

/* ---- tabs ---------------------------------------------------------- */
QTabWidget::pane {
    border: none;
    border-top: 1px solid $border;
}
QTabBar::tab {
    background: transparent;
    color: $muted;
    border: none;
    padding: 8px 16px;
}
QTabBar::tab:selected {
    color: $text;
    border-bottom: 2px solid $accent;
}
QTabBar::tab:hover {
    color: $text;
}

/* ---- buttons (base) ------------------------------------------------ */
QPushButton {
    background: $panel_alt;
    color: $text;
    border: 1px solid $border;
    border-radius: 6px;
    padding: 6px 12px;
}
QPushButton:hover {
    background: $panel_alt_hi;
}
QPushButton:pressed {
    background: $panel_alt_lo;
}
QPushButton:disabled {
    background: $panel;
    color: $muted;
    border: 1px solid $panel_alt;
}

/* ---- button variants ---------------------------------------------- */
QPushButton[variant="primary"] {
    background: $accent;
    color: $white;
    border: 1px solid $accent;
}
QPushButton[variant="primary"]:hover {
    background: $accent_hi;
    border: 1px solid $accent_hi;
}
QPushButton[variant="primary"]:pressed {
    background: $accent_lo;
    border: 1px solid $accent_lo;
}
QPushButton[variant="primary"]:disabled {
    background: $panel_alt;
    color: $muted;
    border: 1px solid $border;
}

QPushButton[variant="success"] {
    background: $ok;
    color: $ink_ok;
    border: 1px solid $ok;
    font-weight: bold;
}
QPushButton[variant="success"]:hover {
    background: $ok_hi;
    border: 1px solid $ok_hi;
}
QPushButton[variant="success"]:pressed {
    background: $ok_lo;
    border: 1px solid $ok_lo;
}
QPushButton[variant="success"]:disabled {
    background: $panel_alt;
    color: $muted;
    border: 1px solid $border;
}

QPushButton[variant="danger"] {
    background: $bad;
    color: $white;
    border: 1px solid $bad;
    font-weight: bold;
}
QPushButton[variant="danger"]:hover {
    background: $bad_hi;
    border: 1px solid $bad_hi;
}
QPushButton[variant="danger"]:pressed {
    background: $bad_lo;
    border: 1px solid $bad_lo;
}
QPushButton[variant="danger"]:disabled {
    background: $panel_alt;
    color: $muted;
    border: 1px solid $border;
}

QPushButton[variant="warning"] {
    background: $warn;
    color: $ink_warn;
    border: 1px solid $warn;
    font-weight: bold;
}
QPushButton[variant="warning"]:hover {
    background: $warn_hi;
    border: 1px solid $warn_hi;
}
QPushButton[variant="warning"]:pressed {
    background: $warn_lo;
    border: 1px solid $warn_lo;
}
QPushButton[variant="warning"]:disabled {
    background: $panel_alt;
    color: $muted;
    border: 1px solid $border;
}

QPushButton[variant="ghost"] {
    background: transparent;
    color: $text;
    border: 1px solid transparent;
}
QPushButton[variant="ghost"]:hover {
    background: $panel_alt;
    border: 1px solid $border;
}
QPushButton[variant="ghost"]:pressed {
    background: $panel_alt_lo;
}
QPushButton[variant="ghost"]:disabled {
    background: transparent;
    color: $muted;
    border: 1px solid transparent;
}

/* ---- button sizes -------------------------------------------------- */
QPushButton[size="big"] {
    min-height: 46px;
    font-size: 16px;
    font-weight: bold;
    padding: 8px 22px;
    border-radius: 8px;
}

/* ---- inputs -------------------------------------------------------- */
QLineEdit, QSpinBox, QDoubleSpinBox, QComboBox {
    background: $input_bg;
    color: $text;
    border: 1px solid $border;
    border-radius: 6px;
    padding: 4px 6px;
    selection-background-color: $accent;
    selection-color: $white;
}
QLineEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus, QComboBox:focus {
    border: 1px solid $accent;
}
QLineEdit:disabled, QSpinBox:disabled, QDoubleSpinBox:disabled, QComboBox:disabled {
    color: $muted;
}
QComboBox::drop-down {
    border: none;
    width: 18px;
}
QComboBox QAbstractItemView {
    background: $panel;
    color: $text;
    border: 1px solid $border;
    selection-background-color: $accent;
    selection-color: $white;
    outline: 0;
}

/* ---- checkbox ------------------------------------------------------ */
QCheckBox {
    spacing: 6px;
    color: $text;
}
QCheckBox::indicator {
    width: 16px;
    height: 16px;
    border-radius: 4px;
    border: 1px solid $border;
    background: $input_bg;
}
QCheckBox::indicator:checked {
    background: $accent;
    border: 1px solid $accent;
}
QCheckBox:disabled {
    color: $muted;
}

/* ---- tables -------------------------------------------------------- */
QTableWidget, QTableView {
    background: $input_bg;
    color: $text;
    border: 1px solid $border;
    border-radius: 6px;
    gridline-color: $border;
    selection-background-color: $accent;
    selection-color: $white;
    outline: 0;
}
QHeaderView::section {
    background: $panel_alt;
    color: $muted;
    border: none;
    border-bottom: 1px solid $border;
    padding: 4px;
}
QTableCornerButton::section {
    background: $panel_alt;
    border: none;
}

/* ---- plain text (log / console) ----------------------------------- */
QPlainTextEdit, QTextEdit {
    background: $code_bg;
    color: $text;
    border: 1px solid $border;
    border-radius: 6px;
    padding: 6px;
    font-family: $mono;
    font-size: 12px;
    selection-background-color: $accent;
    selection-color: $white;
}

/* ---- progress ------------------------------------------------------ */
QProgressBar {
    background: $input_bg;
    color: $text;
    border: 1px solid $border;
    border-radius: 6px;
    text-align: center;
}
QProgressBar::chunk {
    background: $accent;
    border-radius: 6px;
}

/* ---- scroll areas and bars ---------------------------------------- */
QScrollArea {
    background: transparent;
    border: none;
}
QScrollArea QWidget#qt_scrollarea_viewport {
    background: transparent;
    border: none;
}
QScrollBar:vertical {
    background: transparent;
    width: 8px;
    margin: 0;
}
QScrollBar:horizontal {
    background: transparent;
    height: 8px;
    margin: 0;
}
QScrollBar::handle:vertical {
    background: $border;
    border: 1px solid $border;
    border-radius: 4px;
    min-height: 24px;
}
QScrollBar::handle:horizontal {
    background: $border;
    border: 1px solid $border;
    border-radius: 4px;
    min-width: 24px;
}
QScrollBar::handle:vertical:hover, QScrollBar::handle:horizontal:hover {
    background: $muted;
}
QScrollBar::add-line, QScrollBar::sub-line {
    width: 0;
    height: 0;
    border: none;
    background: none;
}
QScrollBar::add-page, QScrollBar::sub-page {
    background: transparent;
}

/* ---- status bar ---------------------------------------------------- */
QStatusBar {
    background: $panel;
    color: $muted;
    border-top: 1px solid $border;
}
QStatusBar::item {
    border: none;
}

/* ---- frames and labels -------------------------------------------- */
QFrame[role="card"] {
    background: $panel;
    border: 1px solid $border;
    border-radius: 8px;
}
QLabel[role="muted"] {
    color: $muted;
}
QLabel[role="h1"] {
    font-size: 18px;
    font-weight: bold;
    color: $text;
}
QLabel[role="h2"] {
    font-size: 14px;
    font-weight: bold;
    color: $text;
}
QLabel[role="value"] {
    font-family: $mono;
    font-size: 20px;
    font-weight: bold;
    color: $text;
}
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
        t[f"{name}_hi"] = _mix(COLORS[name], "#ffffff", 0.12)
        t[f"{name}_lo"] = _mix(COLORS[name], "#000000", 0.15)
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
    from PySide6.QtGui import QFont
    f = app.font()
    f.setPixelSize(13)
    app.setFont(f)
    """Apply Fusion style, dark palette and stylesheet to the application."""
    from PySide6.QtGui import QColor, QPalette

    c = COLORS
    pal = QPalette()
    pal.setColor(QPalette.ColorRole.Window, QColor(c["bg"]))
    pal.setColor(QPalette.ColorRole.WindowText, QColor(c["text"]))
    pal.setColor(QPalette.ColorRole.Base, QColor(_INPUT_BG))
    pal.setColor(QPalette.ColorRole.AlternateBase, QColor(c["panel"]))
    pal.setColor(QPalette.ColorRole.ToolTipBase, QColor(c["panel_alt"]))
    pal.setColor(QPalette.ColorRole.ToolTipText, QColor(c["text"]))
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
    """Restyle a pyqtgraph PlotItem for the dark theme. No-op without pyqtgraph."""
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

    plot_item.showGrid(x=True, y=True, alpha=0.15)

    title_label = getattr(plot_item, "titleLabel", None)
    title = getattr(title_label, "text", "") if title_label is not None else ""
    if title:
        plot_item.setTitle(title, color=text)
