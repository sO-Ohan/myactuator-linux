"""Light engineering themes (SolidWorks, MATLAB) for the rmdsetup GUI.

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

_SOLIDWORKS = {
    "bg": "#e6eaf0",        # workspace (SolidWorks light blue-gray)
    "panel": "#f7f9fc",     # PropertyManager body
    "panel_alt": "#eef1f6",  # buttons, table headers
    "border": "#9db0c6",
    "text": "#1c2733",
    "muted": "#5b6b7d",
    "accent": "#2a6ebb",
    "ok": "#2e8b57",
    "warn": "#b85f00",
    "bad": "#c1272d",
    "info": "#2a6ebb",
    "plot_bg": "#ffffff",
    "header": "#cfdbea",    # PropertyManager header band, tab strip
    "hover": "#ffe9b0",     # SolidWorks signature amber hover
    "hover_border": "#e2a63a",
    "select": "#bcd8f4",
}
_MATLAB = {
    "bg": "#f0f0f0",        # MATLAB Desktop gray
    "panel": "#ffffff",
    "panel_alt": "#f7f7f7",
    "border": "#c4c4c4",
    "text": "#212121",
    "muted": "#6b6b6b",
    "accent": "#0076a8",    # MATLAB blue
    "ok": "#2e7d32",
    "warn": "#c25400",
    "bad": "#b3261e",
    "info": "#0076a8",
    "plot_bg": "#ffffff",
    "header": "#e3e3e3",
    "hover": "#d6e9f6",
    "hover_border": "#0076a8",
    "select": "#cde5f5",
}
THEMES: dict[str, dict[str, str]] = {"solidworks": _SOLIDWORKS, "matlab": _MATLAB}
_PLOT = {
    "solidworks": ["#2a6ebb", "#2e8b57", "#d9730d", "#c1272d", "#7040c8", "#0e7490"],
    "matlab": ["#0072BD", "#D95319", "#EDB120", "#7E2F8E", "#77AC30", "#4DBEEE"],  # MATLAB default line order
}


def _theme_file() -> str:
    import os
    return os.path.join(os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config"), "rmdsetup", "theme")


def current_theme() -> str:
    """Theme name: $RMDSETUP_THEME, else the saved choice, else solidworks."""
    import os
    name = os.environ.get("RMDSETUP_THEME", "").strip().lower()
    if name not in THEMES:
        try:
            name = open(_theme_file()).read().strip().lower()
        except OSError:
            name = ""
    return name if name in THEMES else "solidworks"


def save_theme(name: str) -> None:
    """Persist the theme choice; it takes effect on the next start."""
    import os
    if name in THEMES:
        os.makedirs(os.path.dirname(_theme_file()), exist_ok=True)
        with open(_theme_file(), "w") as f:
            f.write(name + "\n")


THEME_NAME = current_theme()
COLORS: dict[str, str] = dict(THEMES[THEME_NAME])
PLOT_COLORS: list[str] = list(_PLOT[THEME_NAME])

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
QTabBar::tab:hover:!selected { background: $hover; color: $text; border-top: 2px solid $hover_border; }

/* ---- buttons -------------------------------------------------------------- */
QPushButton {
    background: $panel_alt;
    color: $text;
    border: 1px solid $border;
    border-radius: 2px;
    padding: 2px 12px;
    min-height: 18px;
}
QPushButton:hover { background: $hover; border: 1px solid $hover_border; }
QPushButton:pressed { background: $hover_border; }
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
QPushButton[variant="ghost"]:hover { background: $hover; border: 1px solid $hover_border; }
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
    selection-background-color: $select;
    selection-color: $text;
}
QLineEdit:hover, QSpinBox:hover, QDoubleSpinBox:hover, QComboBox:hover { border: 1px solid $hover_border; }
QLineEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus, QComboBox:focus { border: 1px solid $accent; }
QLineEdit:disabled, QSpinBox:disabled, QDoubleSpinBox:disabled, QComboBox:disabled { background: $panel_alt; color: $muted; }
QLineEdit:read-only { background: $panel_alt; }
QComboBox::drop-down { border: none; border-left: 1px solid $border; width: 18px; }
QComboBox::down-arrow { width: 0; height: 0; border-left: 4px solid transparent;
    border-right: 4px solid transparent; border-top: 5px solid $muted; }
QComboBox QAbstractItemView { background: $white; color: $text; border: 1px solid $border;
    selection-background-color: $select; selection-color: $text; outline: 0; }
QAbstractSpinBox::up-button, QAbstractSpinBox::down-button {
    subcontrol-origin: border; width: 16px; background: $panel_alt; border-left: 1px solid $border; }
QAbstractSpinBox::up-button { subcontrol-position: top right; }
QAbstractSpinBox::down-button { subcontrol-position: bottom right; }
QAbstractSpinBox::up-button:hover, QAbstractSpinBox::down-button:hover { background: $hover; }
QAbstractSpinBox::up-arrow { width: 0; height: 0; border-left: 4px solid transparent;
    border-right: 4px solid transparent; border-bottom: 5px solid $muted; }
QAbstractSpinBox::down-arrow { width: 0; height: 0; border-left: 4px solid transparent;
    border-right: 4px solid transparent; border-top: 5px solid $muted; }

QCheckBox { spacing: 6px; color: $text; }
QCheckBox::indicator { width: 14px; height: 14px; border-radius: 0; border: 1px solid $border; background: $input_bg; }
QCheckBox::indicator:hover { border: 1px solid $hover_border; }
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
    selection-background-color: $select;
    selection-color: $text;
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
    selection-background-color: $select;
    selection-color: $text;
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
QScrollBar::handle:vertical:hover, QScrollBar::handle:horizontal:hover { background: $hover_border; }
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
    pal.setColor(QPalette.ColorRole.Highlight, QColor(c["select"]))
    pal.setColor(QPalette.ColorRole.HighlightedText, QColor(c["text"]))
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
