"""Reusable dark-theme display widgets for the motor-control dashboard.

ValueTile  - title / big value / unit / optional sub-line card
LedPanel   - grid of painted status LEDs with labels
Pill       - rounded status badge
ArcGauge   - 240 degree painted arc gauge with centred value

Colours are read from theme.COLORS at call time when that module loads;
otherwise the built-in fallback palette below is used.
"""
from __future__ import annotations

from PySide6.QtCore import QRectF, QSize, Qt
from PySide6.QtGui import QColor, QFont, QPainter, QPen
from PySide6.QtWidgets import (
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

try:
    from .theme import COLORS
except Exception:
    COLORS = {"bg": "#e6eaf0", "panel": "#f7f9fc", "panel_alt": "#eef1f6", "border": "#9db0c6", "text": "#1c2733",
              "muted": "#5b6b7d", "accent": "#2a6ebb", "ok": "#2e8b57", "warn": "#b85f00", "bad": "#c1272d", "info": "#2a6ebb"}
STATE_COLOR = {"normal": COLORS["text"], "ok": COLORS["ok"], "warn": COLORS["warn"], "bad": COLORS["bad"], "idle": COLORS["muted"], "info": COLORS["accent"]}

__all__ = ["ValueTile", "LedPanel", "Pill", "ArcGauge", "COLORS", "STATE_COLOR"]

_MONO = ["JetBrains Mono", "DejaVu Sans Mono", "monospace"]
_DARK_TEXT = "#ffffff"
_LIGHT_TEXT = "#ffffff"
_STATE_KEY = {"normal": "text", "ok": "ok", "warn": "warn", "bad": "bad", "idle": "muted", "info": "accent"}


def _color(key: str) -> str:
    """Hex colour for a theme key, read at call time."""
    return COLORS.get(key, COLORS.get("text", "#e6e9ef"))


def _state_color(state: str) -> str:
    return _color(_STATE_KEY.get(state, "text"))


def _px_font(px: int, bold: bool = False, mono: bool = False) -> QFont:
    f = QFont()
    if mono:
        f.setFamilies(_MONO)
    f.setPixelSize(px)
    f.setBold(bold)
    return f


class ValueTile(QFrame):
    """Card showing a title, a large value with unit, and an optional sub line."""

    def __init__(self, title: str, unit: str = "", fmt: str = "{:.2f}", parent=None):
        super().__init__(parent)
        self.setObjectName("ValueTile")
        self.setProperty("role", "card")
        self._fmt = fmt
        self.setMinimumWidth(130)
        self.setFixedHeight(62)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setStyleSheet(
            "QFrame#ValueTile { background: #ffffff; border: 1px solid %s; border-top: 3px solid %s; border-radius: 0; }"
            % (_color("border"), _color("accent"))
        )

        self._title = QLabel(title.upper())
        tf = _px_font(11)
        tf.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 1.0)
        self._title.setFont(tf)
        self._title.setStyleSheet("color: %s; background: transparent;" % _color("muted"))

        self._value = QLabel("—")
        self._value.setFont(_px_font(22, bold=True, mono=True))

        self._unit = QLabel(unit)
        self._unit.setFont(_px_font(12))
        self._unit.setStyleSheet("color: %s; background: transparent;" % _color("muted"))
        self._unit.setVisible(bool(unit))

        self._sub = QLabel("")
        self._sub.setFont(_px_font(11))
        self._sub.setStyleSheet("color: %s; background: transparent;" % _color("muted"))
        self._sub.setVisible(False)

        row = QHBoxLayout()
        row.setSpacing(6)
        row.addWidget(self._value, 0, Qt.AlignmentFlag.AlignBottom)
        row.addWidget(self._unit, 0, Qt.AlignmentFlag.AlignBottom)
        row.addStretch(1)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(10, 4, 10, 4)
        lay.setSpacing(0)
        lay.addWidget(self._title)
        lay.addLayout(row)
        lay.addWidget(self._sub)
        lay.addStretch(1)

        self.set_value(None)

    def set_value(self, v, state: str = "normal") -> None:
        if v is None:
            text = "—"
            color = _state_color("idle")
        else:
            color = _state_color(state)
            if isinstance(v, str):
                text = v
            elif isinstance(v, (int, float)):
                try:
                    text = self._fmt.format(v)
                except (ValueError, TypeError):
                    text = str(v)
            else:
                text = str(v)
        self._value.setText(text)
        self._value.setStyleSheet("color: %s; background: transparent;" % color)

    def set_sub(self, text: str) -> None:
        self._sub.setText(text)
        self._sub.setVisible(bool(text))


class Led(QWidget):
    """12x12 painted round LED."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._fill = QColor(_color("border"))
        self.setFixedSize(12, 12)

    def set_fill(self, color: QColor) -> None:
        self._fill = QColor(color)
        self.update()

    def paintEvent(self, _event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(QPen(QColor(self._fill).darker(150), 1))
        p.setBrush(self._fill)
        p.drawEllipse(QRectF(0.5, 0.5, 11.0, 11.0))
        p.end()


class LedPanel(QWidget):
    """Grid of LEDs, each followed by a label. items = [(key, label), ...]."""

    def __init__(self, items: list[tuple[str, str]], columns: int = 4, parent=None):
        super().__init__(parent)
        self._leds: dict[str, Led] = {}
        self._labels: dict[str, QLabel] = {}
        grid = QGridLayout(self)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setHorizontalSpacing(14)
        grid.setVerticalSpacing(6)
        columns = max(1, int(columns))
        for i, (key, text) in enumerate(items):
            cell = QWidget()
            h = QHBoxLayout(cell)
            h.setContentsMargins(0, 0, 0, 0)
            h.setSpacing(6)
            led = Led()
            lbl = QLabel(text)
            lbl.setFont(_px_font(12))
            h.addWidget(led, 0, Qt.AlignmentFlag.AlignVCenter)
            h.addWidget(lbl, 1)
            grid.addWidget(cell, i // columns, i % columns)
            self._leds[key] = led
            self._labels[key] = lbl
        self.set_active(set())

    def set_active(self, keys: set) -> None:
        keys = set(keys)
        bad = _color("bad")
        ok = QColor(_color("ok"))
        ok.setAlphaF(0.45)
        muted = _color("muted")
        for key, led in self._leds.items():
            lbl = self._labels[key]
            if key in keys:
                led.set_fill(QColor(bad))
                lbl.setStyleSheet("color: %s; font-weight: bold; background: transparent;" % bad)
            else:
                led.set_fill(ok)
                lbl.setStyleSheet("color: %s; background: transparent;" % muted)

    def set_unknown(self) -> None:
        border = QColor(_color("border"))
        muted = _color("muted")
        for key, led in self._leds.items():
            led.set_fill(border)
            self._labels[key].setStyleSheet("color: %s; background: transparent;" % muted)


class Pill(QLabel):
    """Rounded status badge."""

    def __init__(self, text: str = "", state: str = "idle", parent=None):
        super().__init__(parent)
        self.setObjectName("Pill")
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setFont(_px_font(12, bold=True))
        self.set_state(text, state)

    def set_state(self, text: str, state: str) -> None:
        self.setText(text)
        if state in ("ok", "warn"):
            bg, fg = _state_color(state), _DARK_TEXT
        elif state in ("bad", "info"):
            bg, fg = _state_color(state), _LIGHT_TEXT
        else:
            bg, fg = _color("panel_alt"), _color("muted")
        self.setStyleSheet(
            "QLabel#Pill { background: %s; color: %s; border-radius: 0; padding: 2px 8px; }" % (bg, fg)
        )


class ArcGauge(QWidget):
    """240 degree arc gauge with the value drawn in the centre.

    The track opens at the bottom. The value arc runs from the range minimum,
    or from zero when the range straddles zero, to the current value.
    """

    _START_DEG = 210.0  # lower-left end of the track (fraction 0)
    _SPAN_DEG = 240.0
    _PEN_W = 10.0

    def __init__(self, title: str, unit: str, lo: float, hi: float, warn: float | None = None,
                 bad: float | None = None, fmt: str = "{:.1f}", parent=None):
        super().__init__(parent)
        self._title = title
        self._unit = unit
        self._warn = warn
        self._bad = bad
        self._fmt = fmt
        self._value: float | None = None
        self._lo, self._hi = 0.0, 1.0
        self.set_range(lo, hi)
        self.setMinimumSize(140, 125)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)

    def sizeHint(self) -> QSize:
        return QSize(170, 150)

    def set_range(self, lo: float, hi: float) -> None:
        lo, hi = float(lo), float(hi)
        if lo > hi:
            lo, hi = hi, lo
        if lo == hi:
            hi = lo + 1.0
        self._lo, self._hi = lo, hi
        if self._value is not None:
            self._value = min(max(self._value, lo), hi)
        self.update()

    def set_value(self, v: float | None) -> None:
        if v is None:
            self._value = None
        else:
            self._value = min(max(float(v), self._lo), self._hi)
        self.update()

    def _frac(self, v: float) -> float:
        return (v - self._lo) / (self._hi - self._lo)

    def _angle(self, f: float) -> float:
        return self._START_DEG - self._SPAN_DEG * f

    def _value_color(self, v: float) -> str:
        a = abs(v)
        if self._bad is not None and a >= self._bad:
            return _color("bad")
        if self._warn is not None and a >= self._warn:
            return _color("warn")
        return _color("ok")

    def paintEvent(self, _event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w, h = self.width(), self.height()
        r = max(8.0, min(w / 2.0 - 9.0, (h - 36.0) / 1.866))
        cx = w / 2.0
        cy = 9.0 + r
        rect = QRectF(cx - r, cy - r, 2 * r, 2 * r)

        # track: from pos(1) = -30 deg, counter-clockwise 240 deg to pos(0) = 210 deg
        track = QPen(QColor(_color("border")), self._PEN_W)
        track.setCapStyle(Qt.PenCapStyle.RoundCap)
        p.setPen(track)
        p.drawArc(rect, int(round(self._angle(1.0) * 16)), int(round(self._SPAN_DEG * 16)))

        if self._value is not None:
            anchor = self._frac(0.0) if self._lo < 0.0 < self._hi else 0.0
            f = self._frac(self._value)
            a, b = min(anchor, f), max(anchor, f)
            if b - a > 1e-6:
                arc = QPen(QColor(self._value_color(self._value)), self._PEN_W)
                arc.setCapStyle(Qt.PenCapStyle.RoundCap)
                p.setPen(arc)
                p.drawArc(rect, int(round(self._angle(b) * 16)), int(round(self._SPAN_DEG * (b - a) * 16)))

        if self._value is None:
            text, text_color = "—", _color("muted")
        else:
            try:
                text = self._fmt.format(self._value)
            except (ValueError, TypeError):
                text = str(self._value)
            text_color = _color("text")
        p.setFont(_px_font(20, bold=True, mono=True))
        p.setPen(QColor(text_color))
        p.drawText(QRectF(cx - r, cy - 16, 2 * r, 26), int(Qt.AlignmentFlag.AlignCenter), text)

        p.setFont(_px_font(12))
        p.setPen(QColor(_color("muted")))
        p.drawText(QRectF(cx - r, cy + 10, 2 * r, 16), int(Qt.AlignmentFlag.AlignCenter), self._unit)

        p.setFont(_px_font(11))
        p.drawText(QRectF(0, h - 20, w, 16), int(Qt.AlignmentFlag.AlignCenter), self._title)
        p.end()
