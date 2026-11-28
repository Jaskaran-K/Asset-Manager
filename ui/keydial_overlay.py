"""The Show Layout overlay: a pad's layout in the middle of the screen, as it is now (the profile in use
for the app in front, its layer, the knob's mode), see-through, with keys lighting up as they're
pressed. Like the pop-up it never takes the focus, and the mouse goes through it.
"""

from __future__ import annotations

from typing import Optional

from PySide6.QtCore import QRectF, QSize, Qt, Slot
from PySide6.QtGui import QColor, QCursor, QGuiApplication, QPainter, QPen
from PySide6.QtWidgets import QHBoxLayout, QLabel, QVBoxLayout, QWidget

from core.keydial.actions import describe
from core.keydial import document
from core.keydial.pads import EK21, KD100
from ui.keydial_device import KD100View
from ui.keydial_labels import key_labels
from ui.keydial_pad_view import PadView
from ui.themes import theme_color

OPACITY = 0.94
PAD_NAMES = {KD100: "KD100", "ek21": "EK21"}


class LayoutOverlay(QWidget):
    def __init__(self, service, parent: Optional[QWidget] = None):
        flags = (Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint
                 | Qt.WindowType.WindowDoesNotAcceptFocus | Qt.WindowType.WindowTransparentForInput)
        super().__init__(parent, flags)
        self.service = service
        self.pads: list[str] = []
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(34, 26, 34, 30)
        outer.setSpacing(4)
        self.title = QLabel(self)
        self.title.setObjectName("dialogTitle")
        self.sub = QLabel(self)
        self.sub.setObjectName("pageHint")
        outer.addWidget(self.title)
        outer.addWidget(self.sub)
        row = QHBoxLayout()
        row.setSpacing(18)
        self.views = {KD100: KD100View(self), "ek21": PadView(EK21, self)}
        for view in self.views.values():
            view.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
            view.setMinimumSize(330, 500)
            row.addWidget(view, 1)
        outer.addLayout(row, 1)
        service.button_event.connect(self._on_button)
        service.state_changed.connect(self._on_state)

    def show_pads(self, pad: str) -> None:
        """Show a pad's layout ("both": the KD100's and the EK21's)."""
        self.pads = [KD100, "ek21"] if pad == "both" else [pad if pad in self.views else KD100]
        for name, view in self.views.items():
            view.setVisible(name in self.pads)
        self.refresh()
        self.resize(self._size())
        self._centre()
        self.setWindowOpacity(OPACITY)
        self.show()
        self.raise_()

    def refresh(self) -> None:
        doc, _error = self.service.document()
        profile = self.service.engine.current()[0]
        if document.find(doc, profile) is None:
            profile = "Default"
        parts = []
        for pad in self.pads:
            layer = self.service.engine.layer(pad)
            fn_choice = (self.service.pad_info(pad) or {}).get("fn")
            self.views[pad].set_labels(key_labels(doc, profile, pad, layer, fn_choice))
            modes = document.resolve(doc, profile, pad)["dial"]
            dial = "Dial" if pad == KD100 else "Knob"
            mode = ""
            if modes:
                current = modes[self.service.mode_index(profile, len(modes), pad)]
                mode = f"{dial}: {current.get('name', '')}"
                if pad == KD100:
                    self.views[pad].set_dial_text(mode, f"right: {describe(current.get('cw'))}")
            parts.append(" · ".join(p for p in (PAD_NAMES[pad], mode, f"Layer {layer}" if layer > 1 else "") if p))
        self.title.setText(profile)
        self.sub.setText("     ".join(parts))

    def _size(self) -> QSize:
        return QSize(420 * len(self.pads) + 60, 700)

    def _centre(self) -> None:
        screen = QGuiApplication.screenAt(QCursor.pos()) or QGuiApplication.primaryScreen()
        if screen is None:
            return
        area = screen.availableGeometry()
        self.move(area.center().x() - self.width() // 2, area.center().y() - self.height() // 2)

    @Slot(str, bool, str)
    def _on_button(self, button: str, down: bool, pad: str) -> None:
        if self.isVisible() and pad in self.views:
            self.views[pad].set_pressed(button, down)

    @Slot(str, object, int, int, str)
    def _on_state(self, *_args) -> None:
        if self.isVisible():
            self.refresh()  # (a layer or the knob's mode changed while it shows)

    def hideEvent(self, event) -> None:
        for view in self.views.values():
            for button in list(getattr(view, "_pressed", ())):
                view.set_pressed(button, False)
        super().hideEvent(event)

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        card = QRectF(self.rect()).adjusted(12, 8, -12, -14)
        for n in range(8, 0, -2):  # (a soft shadow)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(0, 0, 0, 16))
            p.drawRoundedRect(card.adjusted(-n / 2, -n / 2 + 4, n / 2, n / 2 + 4), 18, 18)
        p.setPen(QPen(theme_color("border"), 1))
        p.setBrush(theme_color("raised"))
        p.drawRoundedRect(card, 16, 16)
        p.end()
