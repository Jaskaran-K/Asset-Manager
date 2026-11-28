"""KeyDial's picture of a keyboard pad (the EPOMAKER EK21: core.keydial.pads), the counterpart of
ui.keydial_device's KD100: the same signals and methods, so the editor treats them alike.

The pad's own colours are drawn as they are (light keycaps on a dark case, a silver knob); only the
selection, hover and pressed glow use the theme's accent.
"""

from __future__ import annotations

import math
from typing import Optional

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QLinearGradient, QPainter, QPen, QRadialGradient
from PySide6.QtWidgets import QSizePolicy, QToolTip, QWidget

from core.keydial.pads import PadModel
from ui.themes import theme_color

GAP = 0.12  # (of a key's width)
PAD = 0.36


class PadView(QWidget):
    """picked(button): one of the pad's key ids ("DIAL" is the knob)."""

    picked = Signal(str)

    def __init__(self, model: PadModel, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.model = model
        self.setMouseTracking(True)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setMinimumSize(260, 380)
        self._labels: dict[str, tuple[str, str, bool]] = {}
        self._dial_text = ("", "")
        self._selected: Optional[str] = None
        self._hover: Optional[str] = None
        self._pressed: set[str] = set()
        self._lit: set[str] = set()  # (the key check: keys seen)
        self._width = max(k.x + k.w for k in model.keys)
        self._height = max(k.y + k.h for k in model.keys)

    # -- what it shows ---------------------------------------------------------------------------
    def set_labels(self, labels: dict[str, tuple[str, str, bool]]) -> None:
        self._labels = dict(labels)
        self.update()

    def set_dial_text(self, title: str, sub: str) -> None:
        self._dial_text = (title, sub)

    def set_selected(self, button: Optional[str]) -> None:
        self._selected = button
        self.update()

    def selected(self) -> Optional[str]:
        return self._selected

    def set_pressed(self, button: str, down: bool) -> None:
        if down:
            self._pressed.add(button)
        else:
            self._pressed.discard(button)
        self.update()

    def set_held(self, buttons) -> None:
        """Every key held now (the key check)."""
        self._pressed = set(buttons)
        self.update()

    def set_lit(self, buttons) -> None:
        self._lit = set(buttons)
        self.update()

    def sizeHint(self) -> QSize:
        return QSize(380, 560)

    # -- where things are ------------------------------------------------------------------------
    def _unit(self) -> tuple[float, float, float]:
        w_units = self._width + (self._width - 1) * GAP + 2 * PAD
        h_units = self._height + (self._height - 1) * GAP + 2 * PAD
        unit = min((self.width() - 8) / w_units, (self.height() - 8) / h_units)
        return unit, (self.width() - unit * w_units) / 2, (self.height() - unit * h_units) / 2

    def body_rect(self) -> QRectF:
        unit, x, y = self._unit()
        return QRectF(x, y, unit * (self._width + (self._width - 1) * GAP + 2 * PAD),
                      unit * (self._height + (self._height - 1) * GAP + 2 * PAD))

    def key_rect(self, key_id: str) -> QRectF:
        unit, x, y = self._unit()
        key = self.model.key(key_id)
        gap = GAP * unit
        return QRectF(x + PAD * unit + key.x * (unit + gap), y + PAD * unit + key.y * (unit + gap),
                      key.w * unit + (key.w - 1) * gap, key.h * unit + (key.h - 1) * gap)

    def button_at(self, pos: QPointF) -> Optional[str]:
        for key in self.model.keys:
            rect = self.key_rect(key.id)
            if key.id == "DIAL":
                center, radius = rect.center(), rect.width() * 0.47
                if (pos.x() - center.x()) ** 2 + (pos.y() - center.y()) ** 2 <= radius ** 2:
                    return key.id
            elif rect.contains(pos):
                return key.id
        return None

    # -- the mouse -------------------------------------------------------------------------------
    def mouseMoveEvent(self, event) -> None:
        hover = self.button_at(event.position())
        if hover != self._hover:
            self._hover = hover
            self.setCursor(Qt.CursorShape.PointingHandCursor if hover else Qt.CursorShape.ArrowCursor)
            self.update()
        super().mouseMoveEvent(event)

    def leaveEvent(self, event) -> None:
        self._hover = None
        self.update()
        super().leaveEvent(event)

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            button = self.button_at(event.position())
            if button:
                self.picked.emit(button)
                return
        super().mousePressEvent(event)

    def event(self, event) -> bool:
        if event.type() == event.Type.ToolTip:
            button = self.button_at(QPointF(event.pos()))
            if button == "DIAL":
                QToolTip.showText(event.globalPos(), "The knob: click to set its modes and what pressing it does", self)
            elif button:
                name, does, inherited = self._labels.get(button, ("", "", False))
                printed = self.model.key(button).printed
                tip = f"The {printed} key" + (f": {name}" if name else "") + (f" ({does})" if does else "")
                QToolTip.showText(event.globalPos(), tip + (" - from Default" if inherited else "") + ". Click to change it", self)
            else:
                QToolTip.hideText()
            return True
        return super().event(event)

    # -- painting --------------------------------------------------------------------------------
    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.TextAntialiasing)
        unit, _x, _y = self._unit()
        accent = theme_color("accent")
        body = self.body_rect()
        for n in range(8, 0, -2):  # (a soft shadow)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(0, 0, 0, 14))
            p.drawRoundedRect(body.adjusted(-n, -n + 4, n, n + 4), unit * 0.22 + n, unit * 0.22 + n)
        grad = QLinearGradient(0, body.top(), 0, body.bottom())
        grad.setColorAt(0, QColor("#3a3c40"))
        grad.setColorAt(1, QColor("#26272a"))
        p.setPen(QPen(QColor("#55585e"), 1.4))
        p.setBrush(grad)
        p.drawRoundedRect(body, unit * 0.22, unit * 0.22)
        for key in self.model.keys:
            if key.id == "DIAL":
                self._paint_knob(p, unit, accent)
            else:
                self._paint_key(p, key, unit, accent)
        p.end()

    def _glow(self, p: QPainter, key_id: str, accent: QColor) -> Optional[float]:
        selected, down = self._selected == key_id, key_id in self._pressed or key_id in self._lit
        if not (selected or down or self._hover == key_id):
            return None
        glow = QColor(accent)
        glow.setAlphaF(0.5 if down else 0.32 if selected else 0.16)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(glow)
        return glow.alphaF()

    def _paint_knob(self, p: QPainter, unit: float, accent: QColor) -> None:
        rect = self.key_rect("DIAL")
        center, radius = rect.center(), rect.width() * 0.47
        if self._glow(p, "DIAL", accent) is not None:
            p.drawEllipse(center, radius + 5, radius + 5)
        knob = QRadialGradient(QPointF(center.x() - radius * 0.3, center.y() - radius * 0.4), radius * 1.6)
        knob.setColorAt(0, QColor("#e6e8eb"))
        knob.setColorAt(1, QColor("#8d9096"))
        p.setBrush(knob)
        p.setPen(QPen(accent, 2.6) if self._selected == "DIAL" else QPen(QColor("#b9bcc1"), 1))
        p.drawEllipse(center, radius, radius)
        p.setPen(QPen(QColor(0, 0, 0, 40), 1))
        for n in range(24):  # (the knurling)
            a = n * math.pi / 12
            p.drawLine(QPointF(center.x() + math.cos(a) * radius * 0.82, center.y() + math.sin(a) * radius * 0.82),
                       QPointF(center.x() + math.cos(a) * radius * 0.97, center.y() + math.sin(a) * radius * 0.97))

    def _paint_key(self, p: QPainter, key, unit: float, accent: QColor) -> None:
        rect = self.key_rect(key.id)
        if self._glow(p, key.id, accent) is not None:
            p.drawRoundedRect(rect.adjusted(-4, -4, 4, 4), unit * 0.12, unit * 0.12)
        down = key.id in self._pressed
        grad = QLinearGradient(0, rect.top(), 0, rect.bottom())
        grad.setColorAt(0, QColor("#ffffff") if down else QColor("#f4f4f2"))
        grad.setColorAt(1, QColor("#e6e6e2") if down else QColor("#d9d9d6"))
        p.setPen(QPen(accent, 2.6) if self._selected == key.id else QPen(QColor("#9c9c98"), 1))
        p.setBrush(grad)
        p.drawRoundedRect(rect, unit * 0.09, unit * 0.09)
        if self._labels:
            name, does, inherited = self._labels.get(key.id, ("", "", False))
        else:
            name, does, inherited = key.printed, "", False
        inner = rect.adjusted(4, 0, -4, 0)
        p.setFont(self._font(unit * 0.17, QFont.Weight.DemiBold))
        p.setPen(QColor("#222326") if not inherited else QColor("#55565a"))
        p.drawText(inner.adjusted(0, 0, 0, -rect.height() * 0.14 if does else 0), int(Qt.AlignmentFlag.AlignCenter),
                   self._fit(p, name, inner.width()))
        if does:
            p.setFont(self._font(unit * 0.135))
            p.setPen(QColor("#6d6e72"))
            top = rect.height() * 0.36 if key.h < 1.5 else unit * 0.36
            p.drawText(inner.adjusted(0, top, 0, 0), int(Qt.AlignmentFlag.AlignCenter), self._fit(p, does, inner.width()))
        if inherited:  # (a small dot: it does what Default does)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor("#8a8b8f"))
            p.drawEllipse(QPointF(rect.right() - 7, rect.top() + 7), 2.2, 2.2)

    @staticmethod
    def _font(pixels: float, weight: QFont.Weight = QFont.Weight.Normal) -> QFont:
        font = QFont()
        font.setPixelSize(max(8, int(pixels)))
        font.setWeight(weight)
        return font

    @staticmethod
    def _fit(p: QPainter, text: str, width: float) -> str:
        return QFontMetricsF(p.font()).elidedText(text, Qt.TextElideMode.ElideRight, width)
