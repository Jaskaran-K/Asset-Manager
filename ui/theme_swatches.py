"""A theme's little preview (Settings > Appearance, and KeyDial's Look window): its background, toolbar
strip, sidebar and accent, drawn from its colours."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QBrush, QColor, QLinearGradient, QPainter, QPixmap

from ui.themes import THEMES, parse_color


def theme_background(theme_id: str, width: int, height: int) -> QBrush:
    """Brush for a theme's window background (a colour, or a gradient: Dark Purple's)."""
    from ui.theme_pack import gradient_stops

    value = THEMES[theme_id]["window_bg"]
    stops = gradient_stops(value)
    if stops:
        background = QLinearGradient(0, 0, width, height)
        for at, color in stops:
            background.setColorAt(at, parse_color(color))
        return QBrush(background)
    return QBrush(parse_color(value))


def theme_swatch(theme_id: str, width: int = 64, height: int = 40) -> QPixmap:
    """Miniature preview of a theme: background, toolbar strip, sidebar and accent."""
    t = THEMES[theme_id]
    pix = QPixmap(width, height)
    pix.fill(Qt.GlobalColor.transparent)
    p = QPainter(pix)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)

    p.setBrush(theme_background(theme_id, width, height))
    p.setPen(parse_color(t["button_border"]))
    p.drawRoundedRect(0, 0, width - 1, height - 1, 6, 6)

    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(parse_color(t["button"]))
    p.drawRoundedRect(4, 4, width - 9, 7, 2, 2)
    p.setBrush(parse_color(t["accent"]))
    p.drawRoundedRect(5, 5, 12, 5, 2, 2)
    p.drawRoundedRect(4, 15, 16, 5, 2, 2)
    p.setBrush(parse_color(t["thumb_border"]))
    for i in range(3):
        p.drawRoundedRect(25 + i * 12, 15, 9, 9, 2, 2)
        p.drawRoundedRect(25 + i * 12, 27, 9, 9, 2, 2)
    p.end()
    return pix


__all__ = ["QColor", "theme_background", "theme_swatch"]
