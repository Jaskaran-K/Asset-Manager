"""KeyDial's dialogs for a keyboard pad (the EPOMAKER EK21):

SetUpPadDialog   back it up, give its keys KeyDial's codes (the Fn key: keep / tap-hold / KeyDial's)
CheckKeysDialog  press each key and see it light up: what the pad says is held (over USB, as VIA's key
                 tester), and what reaches KeyDial
PadDialog        how it's set up, and Check Keys / Set Up Again / Give Normal Keys Back
"""

from __future__ import annotations

from typing import Optional

from PySide6.QtCore import Qt, QTimer, Slot
from PySide6.QtWidgets import (
    QApplication, QButtonGroup, QDialog, QFrame, QGridLayout, QHBoxLayout, QLabel, QMessageBox, QPushButton,
    QRadioButton, QVBoxLayout, QWidget,
)

from core.keydial import pad_setup
from core.keydial.pads import PadModel
from ui.controls import ghost_button
from ui.keydial_pad_view import PadView

BASE2_TEXT = {
    "numpad": ("A plain number pad", "Fn + 9 switches the pad between KeyDial and an ordinary number pad: handy for "
               "typing numbers, and it works when KeyDial isn't running."),
    "keydial": ("KeyDial on both", "Fn + 9 changes nothing: both base layers are KeyDial's."),
}

FN_TEXT = {
    "keep": ("A", "Keep it as Fn", "19 keys for KeyDial. Fn + key still switches 2.4G / Bluetooth, the battery check "
             "and the lighting."),
    "tap": ("B", "Tap for KeyDial, hold for Fn", "20 keys. A tap does its KeyDial action when you let go; held, "
            "it's Fn as now."),
    "all": ("C", "All 20 for KeyDial", "No Fn until you give the pad its normal keys back: 2.4G / Bluetooth "
            "switching needs that."),
}


def _title(text: str, parent: QWidget) -> QLabel:
    label = QLabel(text, parent)
    label.setObjectName("dialogTitle")
    return label


def _hint(text: str, parent: QWidget) -> QLabel:
    label = QLabel(text, parent)
    label.setObjectName("pageHint")
    label.setWordWrap(True)
    return label


def _card(parent: QWidget) -> tuple[QFrame, QVBoxLayout]:
    frame = QFrame(parent)
    frame.setObjectName("settingCard")
    column = QVBoxLayout(frame)
    column.setContentsMargins(14, 10, 14, 10)
    column.setSpacing(4)
    return frame, column


def _primary(text: str, tip: str, parent: QWidget) -> QPushButton:
    button = QPushButton(text, parent)
    button.setObjectName("primaryBtn")
    button.setToolTip(tip)
    button.setCursor(Qt.CursorShape.PointingHandCursor)
    return button


class SetUpPadDialog(QDialog):
    def __init__(self, service, model: PadModel, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.service, self.model = service, model
        self.setWindowTitle(f"Set Up the {model.name}")
        self.setMinimumWidth(760)
        column = QVBoxLayout(self)
        column.setContentsMargins(24, 20, 24, 18)
        column.setSpacing(10)
        column.addWidget(_title(f"Set Up the {model.name} for KeyDial", self))
        found = pad_setup.connected(model)
        self.found = _hint(f"Found on USB: {model.name} ({model.vendor_id:04X}:{model.product_id:04X}). KeyDial only "
                           "opens this pad: your other keyboards are never touched." if found else
                           f"Plug the {model.name} in with its USB cable: VIA (how KeyDial sets it up) only works "
                           "over the cable.", self)
        column.addWidget(self.found)
        steps = (("Back up its keys", "All its layers and the knob, kept in KeyDial's folder: Give Normal Keys Back "
                  "writes them back."),
                 ("Give each key a KeyDial code", "Codes no keyboard has. KeyDial catches them, so apps never see "
                  "them. The Fn layer (2.4G, Bluetooth, lighting) stays as it is."),
                 ("Check the keys", "Press each key: it lights up. Hold several to see the pad report them all."))
        for n, (title, body) in enumerate(steps):
            card, inner = _card(self)
            head = QLabel(f"{n + 1}.  {title}", card)
            head.setObjectName("cardTitle")
            inner.addWidget(head)
            inner.addWidget(_hint(body, card))
            column.addWidget(card)
        column.addWidget(_hint("THE FN KEY (it switches 2.4G / Bluetooth and the lighting)", self))
        choices = QHBoxLayout()
        self.fn_group = QButtonGroup(self)
        current = (service.pad_info(model.id) or {}).get("fn", "tap")
        for value in ("keep", "tap", "all"):
            letter, title, body = FN_TEXT[value]
            card, inner = _card(self)
            radio = QRadioButton(f"{letter}.  {title}", card)
            radio.setToolTip(body)
            radio.setProperty("fn", value)
            radio.setChecked(value == current)
            self.fn_group.addButton(radio)
            inner.addWidget(radio)
            inner.addWidget(_hint(body, card))
            inner.addStretch(1)
            choices.addWidget(card, 1)
        column.addLayout(choices)
        column.addWidget(_hint("LAYER 1 (the pad's second base layer: Fn + 9 switches to it, and back)", self))
        base2_row = QHBoxLayout()
        self.base2_group = QButtonGroup(self)
        current_base2 = (service.pad_info(model.id) or {}).get("base2", "numpad")
        for value in ("numpad", "keydial"):
            title, body = BASE2_TEXT[value]
            card, inner = _card(self)
            radio = QRadioButton(title, card)
            radio.setToolTip(body)
            radio.setProperty("base2", value)
            radio.setChecked(value == current_base2)
            self.base2_group.addButton(radio)
            inner.addWidget(radio)
            inner.addWidget(_hint(body, card))
            inner.addStretch(1)
            base2_row.addWidget(card, 1)
        column.addLayout(base2_row)
        self.progress = _hint("Takes a moment over USB. The pad keeps it when you switch to 2.4G or Bluetooth.", self)
        column.addWidget(self.progress)
        footer = QHBoxLayout()
        footer.addStretch(1)
        cancel = ghost_button(None, "Leave the pad as it is", "Cancel", parent=self)
        cancel.clicked.connect(self.reject)
        footer.addWidget(cancel)
        self.go = _primary("Set Up Pad", "Back the pad up, then give its keys KeyDial's codes", self)
        self.go.setEnabled(found)
        self.go.clicked.connect(self.set_up)
        footer.addWidget(self.go)
        column.addLayout(footer)

    def fn_choice(self) -> str:
        checked = self.fn_group.checkedButton()
        return checked.property("fn") if checked is not None else "tap"

    def base2_choice(self) -> str:
        checked = self.base2_group.checkedButton()
        return checked.property("base2") if checked is not None else "numpad"

    @Slot()
    def set_up(self) -> None:
        self.go.setEnabled(False)
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            self.service.set_up_pad(self.model.id, self.fn_choice(), progress=self._progress, base2=self.base2_choice())
        except pad_setup.PadSetupError as exc:
            QApplication.restoreOverrideCursor()
            QMessageBox.warning(self, "Set Up Pad", str(exc))
            self.go.setEnabled(True)
            return
        QApplication.restoreOverrideCursor()
        self.accept()
        check = CheckKeysDialog(self.service, self.model, self.parent())
        check.exec()

    def _progress(self, message: str) -> None:
        self.progress.setText(message + "...")
        QApplication.processEvents()


class CheckKeysDialog(QDialog):
    POLL_MS = 30

    def __init__(self, service, model: PadModel, parent: Optional[QWidget] = None, via_pad=None, connect: bool = True):
        super().__init__(parent)
        self.service, self.model = service, model
        self.setWindowTitle(f"Check the {model.name}'s Keys")
        self.setMinimumSize(860, 620)
        self.seen: set[str] = set()  # (keys pressed: by the pad's switches, or reaching KeyDial)
        self.turns: set[int] = set()
        self.most = 0
        self._held: set[str] = set()
        self._by_pos = {(k.row, k.col): k.id for k in model.keys}
        self._via = via_pad
        if self._via is None and connect:  # (connect=False: the self-test, which never opens a pad)
            try:
                self._via = pad_setup.open_pad(model)
            except Exception:  # (not on USB: only what reaches KeyDial)
                self._via = None
        outer = QVBoxLayout(self)
        outer.setContentsMargins(24, 20, 24, 18)
        outer.addWidget(_title(f"Check the {model.name}'s Keys", self))
        body = QHBoxLayout()
        self.view = PadView(model, self)
        self.view.setMinimumSize(340, 480)
        body.addWidget(self.view, 1)
        right = QVBoxLayout()
        self.summary = QLabel(self)
        self.summary.setObjectName("cardTitle")
        right.addWidget(self.summary)
        grid = QGridLayout()
        grid.setVerticalSpacing(10)
        self.rows: dict[str, QLabel] = {}
        for n, (key, name) in enumerate((("keys", "Keys pressed"), ("turns", "Knob turned right / left"),
                                         ("press", "Knob pressed"), ("now", "Held at once (now)"),
                                         ("most", "Most held at once"))):
            grid.addWidget(QLabel(name, self), n, 0)
            value = QLabel(self)
            value.setObjectName("cardTitle")
            grid.addWidget(value, n, 1)
            self.rows[key] = value
        right.addLayout(grid)
        right.addSpacing(10)
        right.addWidget(_hint("Keys light up while held. Several held at once all light up: that's the check that "
                              "the pad reports chords." + ("" if self._via is not None else
                              " (Not on USB: only keys reaching KeyDial show.)"), self))
        right.addStretch(1)
        body.addLayout(right, 1)
        outer.addLayout(body, 1)
        footer = QHBoxLayout()
        footer.addStretch(1)
        done = _primary("Done", "Close the key check", self)
        done.clicked.connect(self.accept)
        footer.addWidget(done)
        outer.addLayout(footer)
        service.button_event.connect(self._on_button)
        service.dial_turned.connect(self._on_dial)
        self.timer = QTimer(self)
        self.timer.setInterval(self.POLL_MS)
        self.timer.timeout.connect(self._poll)
        if self._via is not None:
            self.timer.start()
        self._refresh()

    @Slot()
    def _poll(self) -> None:
        try:
            held = {self._by_pos[pos] for pos in self._via.held() if pos in self._by_pos}
        except Exception:  # (unplugged)
            self.timer.stop()
            return
        if held != self._held:
            self._held = held
            self.seen |= held
            self.most = max(self.most, len(held))
            self._refresh()

    @Slot(str, bool, str)
    def _on_button(self, button: str, down: bool, pad: str) -> None:
        if pad != self.model.id:
            return
        if down:
            self.seen.add(button)
        if self._via is None:  # (what KeyDial gets is all there is to show)
            self._held = self._held | {button} if down else self._held - {button}
            self.most = max(self.most, len(self._held))
        self._refresh()

    @Slot(int, str)
    def _on_dial(self, step: int, pad: str) -> None:
        if pad == self.model.id:
            self.turns.add(step)
            self._refresh()

    def _refresh(self) -> None:
        keys = [k.id for k in self.model.keys if k.id != "DIAL"]
        pressed = len([k for k in keys if k in self.seen])
        checked = pressed + len(self.turns) + ("DIAL" in self.seen)
        self.summary.setText(f"{checked} of {len(keys) + 3} keys and knob turns checked")
        self.rows["keys"].setText(f"{pressed} of {len(keys)}")
        self.rows["turns"].setText({0: "not yet", 1: "one way so far", 2: "both ways"}[len(self.turns)])
        self.rows["press"].setText("yes" if "DIAL" in self.seen else "not yet")
        names = [self.model.key(k).printed for k in sorted(self._held)]
        self.rows["now"].setText(f"{len(self._held)}: {', '.join(names)}" if self._held else "-")
        self.rows["most"].setText(str(self.most))
        self.view.set_lit(self.seen)
        self.view.set_held(self._held)

    def done(self, result: int) -> None:
        self.timer.stop()
        if self._via is not None:
            self._via.close()
            self._via = None
        super().done(result)


class PadDialog(QDialog):
    """A pad's settings: how it's set up, and what can be done with it."""

    def __init__(self, service, model: PadModel, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.service, self.model = service, model
        self.setWindowTitle(f"Pad: {model.name}")
        self.setMinimumWidth(640)
        column = QVBoxLayout(self)
        column.setContentsMargins(24, 20, 24, 18)
        column.setSpacing(10)
        column.addWidget(_title(f"Pad: {model.name}", self))
        info = service.pad_info(model.id) or {}
        grid = QGridLayout()
        rows = (("Set up for KeyDial", f"{info.get('set_up', '')}  ·  Fn key: {FN_TEXT[info.get('fn', 'tap')][1]}"),
                ("Layer 1 (Fn + 9)", BASE2_TEXT[info.get("base2", "keydial")][0]),
                ("Connected", service.pad_status(model.id)[0]),
                ("Backup of its own keys", info.get("original", "")))
        for n, (name, value) in enumerate(rows):
            grid.addWidget(_hint(name, self), n, 0)
            label = QLabel(value, self)
            label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            label.setWordWrap(True)
            grid.addWidget(label, n, 1)
        grid.setColumnStretch(1, 1)
        column.addLayout(grid)
        for title, body, text, tip, slot in (
                ("Check Keys", "Press each key and see it light up.", "Check Keys", "Press each key to check it",
                 self.check),
                ("The Pad's Own Keys (VIA)", "Every layer as VIA shows it: the Fn layers (wireless, battery, lighting), "
                 "the number pad layer, the knob and the lighting. Changes go to the pad straight away.",
                 "Edit...", "Change the pad's own keys, knob and lighting (over USB)", self.edit_via),
                ("Set Up Again", "After a firmware update, or to change the Fn or layer 1 choice.", "Set Up Again",
                 "Write KeyDial's codes again (backed up first)", self.set_up_again),
                ("Give Normal Keys Back", "Writes the backup back: the pad is a number pad again, also when KeyDial isn't "
                 "running. Use it before uninstalling KeyDial.", "Give Normal Keys Back",
                 "Write the pad's own keys back (over USB)", self.restore)):
            card, inner = _card(self)
            row = QHBoxLayout()
            text_column = QVBoxLayout()
            head = QLabel(title, card)
            head.setObjectName("cardTitle")
            text_column.addWidget(head)
            text_column.addWidget(_hint(body, card))
            row.addLayout(text_column, 1)
            button = ghost_button(None, tip, text, parent=card)
            button.clicked.connect(slot)
            row.addWidget(button)
            inner.addLayout(row)
            column.addWidget(card)
        column.addWidget(_hint("Set up, the pad's keys send codes no app uses, so they do nothing until KeyDial runs "
                               "(it starts with Windows).", self))
        footer = QHBoxLayout()
        footer.addStretch(1)
        close = _primary("Close", "Close", self)
        close.clicked.connect(self.accept)
        footer.addWidget(close)
        column.addLayout(footer)

    @Slot()
    def check(self) -> None:
        CheckKeysDialog(self.service, self.model, self).exec()

    @Slot()
    def edit_via(self) -> None:
        from ui.keydial_via_editor import ViaEditorDialog

        try:
            pad = pad_setup.open_pad(self.model)
        except pad_setup.PadSetupError as exc:
            QMessageBox.information(self, "The Pad's Own Keys", str(exc))
            return
        ViaEditorDialog(self.service, self.model, pad, self).exec()

    @Slot()
    def set_up_again(self) -> None:
        self.accept()
        SetUpPadDialog(self.service, self.model, self.parent()).exec()

    @Slot()
    def restore(self) -> None:
        answer = QMessageBox.question(self, "Give Normal Keys Back",
                                      f"Write the {self.model.name}'s own keys back? KeyDial stops using it until you "
                                      "set it up again.")
        if answer != QMessageBox.StandardButton.Yes:
            return
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            self.service.restore_pad(self.model.id)
        except pad_setup.PadSetupError as exc:
            QApplication.restoreOverrideCursor()
            QMessageBox.warning(self, "Give Normal Keys Back", str(exc))
            return
        QApplication.restoreOverrideCursor()
        QMessageBox.information(self, "Give Normal Keys Back", f"The {self.model.name} has its own keys again.")
        self.accept()
