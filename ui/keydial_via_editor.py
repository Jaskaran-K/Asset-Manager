"""KeyDial's VIA editor for the EPOMAKER EK21: every layer of the pad's own keymap, its knob on each layer
and its lighting, written to the pad as soon as they're picked (over USB, through core.keydial.via).

Layers 0 and 1 hold KeyDial's codes where KeyDial set the pad up (shown as "KeyDial"): changing one there
means KeyDial no longer gets that key, so it asks first. Layers 2 and 3 are the Fn layers. Everything is
backed up when the editor opens: Undo My Changes writes that back.
"""

from __future__ import annotations

from typing import Optional

from PySide6.QtCore import QSize, Qt, Slot
from PySide6.QtGui import QColor, QIcon, QPixmap
from PySide6.QtWidgets import (
    QColorDialog, QComboBox, QDialog, QGridLayout, QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem,
    QMessageBox, QSlider, QVBoxLayout, QWidget,
)

from core.keydial import qmk_keycodes
from core.keydial.pads import (
    EK21_EFFECTS, EK21_LAYER_NAMES, LIGHT_BRIGHTNESS, LIGHT_BRIGHTNESS_MAX, LIGHT_COLOUR, LIGHT_EFFECT, LIGHT_SPEED,
    LIGHTING_CHANNEL, PadModel,
)
from core.keydial.via import ViaError
from ui.controls import ghost_button, section_heading, segmented
from ui.keydial_pad_view import PadView

KNOB_RIGHT, KNOB_LEFT = "KNOB_RIGHT", "KNOB_LEFT"


class ViaEditorDialog(QDialog):
    def __init__(self, service, model: PadModel, pad, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.service, self.model, self.pad = service, model, pad
        self.setWindowTitle(f"{model.name}: the Pad's Own Keys")
        self.setMinimumSize(1180, 760)
        self.layer = 2
        self.target: Optional[str] = None  # (a key id, or the knob turned right / left)
        self._asked_keydial = False
        self._lighting_changed = False
        self.backup = pad.backup()  # (as it was when the editor opened: Undo My Changes)
        self.codes = self._read_codes()
        info = service.pad_info(model.id) or {}
        names = list(EK21_LAYER_NAMES)
        if info:
            names[0] = "Base (KeyDial)"
            names[1] = "Base 2 (number pad)" if info.get("base2") == "numpad" else "Base 2 (KeyDial)"

        outer = QVBoxLayout(self)
        outer.setContentsMargins(24, 18, 24, 16)
        title = QLabel(f"{model.name}: the Pad's Own Keys (VIA)", self)
        title.setObjectName("dialogTitle")
        outer.addWidget(title)
        self.layer_track, self.layer_group = segmented(
            tuple((str(n), f"{n} · {name}", f"The pad's layer {n}") for n, name in enumerate(names)),
            str(self.layer), self)
        self.layer_group.buttonClicked.connect(self._on_layer)
        outer.addWidget(self.layer_track, 0, Qt.AlignmentFlag.AlignLeft)
        body = QHBoxLayout()
        body.setSpacing(20)
        left = QVBoxLayout()
        self.view = PadView(model, self)
        self.view.setMinimumSize(360, 520)
        self.view.picked.connect(self.pick)
        left.addWidget(self.view, 1)
        knob = QHBoxLayout()
        self.knob_right = ghost_button(None, "Pick what turning the knob right does on this layer", "", parent=self)
        self.knob_right.clicked.connect(self._pick_right)
        self.knob_left = ghost_button(None, "Pick what turning the knob left does on this layer", "", parent=self)
        self.knob_left.clicked.connect(self._pick_left)
        knob.addWidget(self.knob_right)
        knob.addWidget(self.knob_left)
        left.addLayout(knob)
        body.addLayout(left, 1)

        right = QVBoxLayout()
        self.target_title = QLabel(self)
        self.target_title.setObjectName("pageTitle")
        self.target_sub = QLabel(self)
        self.target_sub.setObjectName("pageHint")
        right.addWidget(self.target_title)
        right.addWidget(self.target_sub)
        self.groups = qmk_keycodes.categories(model.matrix.layers)
        group_names = [name for name, _entries in self.groups] + ["KeyDial", "Any Code"]
        self.group_track, self.group_buttons = segmented(
            tuple((name, name, f"Codes: {name}") for name in group_names), "Basic", self)
        self.group_buttons.buttonClicked.connect(self._on_group)
        right.addWidget(self.group_track)
        self.code_list = QListWidget(self)
        self.code_list.setObjectName("kdCodes")
        self.code_list.setViewMode(QListWidget.ViewMode.IconMode)
        self.code_list.setFlow(QListWidget.Flow.LeftToRight)
        self.code_list.setWrapping(True)
        self.code_list.setResizeMode(QListWidget.ResizeMode.Adjust)
        self.code_list.setGridSize(QSize(132, 40))
        self.code_list.setUniformItemSizes(True)
        self.code_list.setMovement(QListWidget.Movement.Static)
        self.code_list.setToolTip("Click a code to give it to the picked key (written to the pad straight away)")
        self.code_list.itemClicked.connect(self._on_code)
        right.addWidget(self.code_list, 1)
        any_row = QHBoxLayout()
        self.any_code = QLineEdit(self)
        self.any_code.setPlaceholderText("Any QMK code, e.g. 0x4265")
        any_row.addWidget(self.any_code, 1)
        self.any_button = ghost_button("check", "Give the picked key this code", "Write", parent=self)
        self.any_button.clicked.connect(self._on_any_code)
        any_row.addWidget(self.any_button)
        self.any_widgets = (self.any_code, self.any_button)
        right.addLayout(any_row)

        right.addWidget(section_heading("Lighting", self))
        light = QGridLayout()
        self.brightness = QSlider(Qt.Orientation.Horizontal, self)
        self.brightness.setRange(0, LIGHT_BRIGHTNESS_MAX)
        self.brightness.setToolTip("How bright the pad's lighting is")
        self.speed = QSlider(Qt.Orientation.Horizontal, self)
        self.speed.setRange(0, 255)
        self.speed.setToolTip("How fast the lighting effect moves")
        self.effect = QComboBox(self)
        self.effect.addItems(EK21_EFFECTS)
        self.effect.setToolTip("The lighting effect")
        self.colour = ghost_button(None, "The lighting's colour", "Colour...", parent=self)
        self.colour.clicked.connect(self._pick_colour)
        for row, (name, widget) in enumerate((("Brightness", self.brightness), ("Effect", self.effect),
                                              ("Effect speed", self.speed), ("Colour", self.colour))):
            light.addWidget(QLabel(name, self), row, 0)
            light.addWidget(widget, row, 1)
        light.setColumnStretch(1, 1)
        right.addLayout(light)
        body.addLayout(right, 1)
        outer.addLayout(body, 1)

        footer = QHBoxLayout()
        undo = ghost_button("refresh", "Write back the keys, knob and lighting the pad had when this window opened",
                            "Undo My Changes", parent=self)
        undo.clicked.connect(self.undo_all)
        footer.addWidget(undo)
        footer.addStretch(1)
        self.status = QLabel(self)
        self.status.setObjectName("pageHint")
        footer.addWidget(self.status)
        done = ghost_button("check", "Close (the lighting is kept on the pad)", "Done", parent=self)
        done.clicked.connect(self.accept)
        footer.addWidget(done)
        outer.addLayout(footer)

        self._read_lighting()
        self.brightness.valueChanged.connect(self._on_brightness)
        self.speed.valueChanged.connect(self._on_speed)
        self.effect.activated.connect(self._on_effect)
        self._show_group("Basic")
        self.pick(self.model.keys[1].id)
        self._refresh()

    # -- reading ---------------------------------------------------------------------------------
    def _read_codes(self) -> dict:
        m = self.model.matrix
        data = bytes.fromhex(self.backup["keymap"])
        codes = {}
        for layer in range(m.layers):
            for row in range(m.rows):
                for col in range(m.cols):
                    at = ((layer * m.rows + row) * m.cols + col) * 2
                    codes[(layer, row, col)] = int.from_bytes(data[at:at + 2], "big")
        for layer, per_encoder in enumerate(self.backup["encoders"]):
            codes[(layer, KNOB_RIGHT)], codes[(layer, KNOB_LEFT)] = per_encoder[0]
        return codes

    def _read_lighting(self) -> None:
        try:
            self.brightness.setValue(self.pad.custom_get(LIGHTING_CHANNEL, LIGHT_BRIGHTNESS)[0])
            self.effect.setCurrentIndex(min(len(EK21_EFFECTS) - 1, self.pad.custom_get(LIGHTING_CHANNEL, LIGHT_EFFECT)[0]))
            self.speed.setValue(self.pad.custom_get(LIGHTING_CHANNEL, LIGHT_SPEED)[0])
            hue, sat = self.pad.custom_get(LIGHTING_CHANNEL, LIGHT_COLOUR, 2)
            self._set_colour_button(hue, sat)
        except (ViaError, IndexError):
            for widget in (self.brightness, self.effect, self.speed, self.colour):
                widget.setEnabled(False)

    def _code_at(self, layer: int, target: str) -> int:
        if target in (KNOB_RIGHT, KNOB_LEFT):
            return self.codes[(layer, target)]
        key = self.model.key(target)
        return self.codes[(layer, key.row, key.col)]

    # -- showing ---------------------------------------------------------------------------------
    def _refresh(self) -> None:
        labels = {}
        for key in self.model.keys:
            short, title = qmk_keycodes.name(self._code_at(self.layer, key.id))
            labels[key.id] = (short or "Nothing", "" if short == title else "", False)
        self.view.set_labels(labels)
        self.view.set_selected(self.target if self.target not in (KNOB_RIGHT, KNOB_LEFT) else None)
        for button, target, word in ((self.knob_right, KNOB_RIGHT, "right"), (self.knob_left, KNOB_LEFT, "left")):
            button.setText(f"Knob {word}: {qmk_keycodes.name(self._code_at(self.layer, target))[0] or 'nothing'}")
            button.setCheckable(True)
            button.setChecked(self.target == target)
        if self.target:
            code = self._code_at(self.layer, self.target)
            self.target_title.setText(qmk_keycodes.name(code)[1])
            where = ("the knob turned right" if self.target == KNOB_RIGHT else "the knob turned left"
                     if self.target == KNOB_LEFT else f"the {self.model.key(self.target).printed} key")
            self.target_sub.setText(f"Layer {self.layer} · {where} · {code:#06x} · "
                                    "written to the pad as soon as you pick")

    @Slot(str)
    def pick(self, target: str) -> None:
        self.target = target
        self._refresh()

    def _pick_right(self) -> None:
        self.pick(KNOB_RIGHT)

    def _pick_left(self) -> None:
        self.pick(KNOB_LEFT)

    def _on_layer(self, button) -> None:
        self.layer = int(button.property("value"))
        self._refresh()

    def _on_group(self, button) -> None:
        self._show_group(button.property("value"))

    def _show_group(self, group: str) -> None:
        self.code_list.clear()
        for widget in self.any_widgets:
            widget.setVisible(group == "Any Code")
        if group == "KeyDial":
            entries = [(-1, "KeyDial's code", "Give this key back its KeyDial code (layers 0 and 1)")]
        elif group == "Any Code":
            entries = []
        else:
            entries = next(e for name, e in self.groups if name == group)
        for code, label, title in entries:
            item = QListWidgetItem(label)
            item.setData(Qt.ItemDataRole.UserRole, code)
            item.setToolTip(title)
            item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            item.setSizeHint(QSize(126, 34))
            self.code_list.addItem(item)

    # -- writing ---------------------------------------------------------------------------------
    def _on_code(self, item: QListWidgetItem) -> None:
        code = item.data(Qt.ItemDataRole.UserRole)
        if code == -1:
            if self.target in (None, KNOB_RIGHT, KNOB_LEFT):
                return
            info = self.service.pad_info(self.model.id) or {}
            code = self.model.keycode_for(self.target, min(self.layer, 1), info.get("fn", "tap"))
        self.write(code)

    def _on_any_code(self) -> None:
        try:
            code = int(self.any_code.text().strip(), 0)
        except ValueError:
            self.status.setText("That isn't a code: write it like 0x4265")
            return
        if 0 <= code <= 0xFFFF:
            self.write(code)

    def write(self, code: int) -> None:
        """Give the picked key (or knob turn) on this layer a code, on the pad."""
        if self.target is None:
            return
        current = self._code_at(self.layer, self.target)
        if current == code:
            return
        is_keydial = qmk_keycodes.name(current)[0] == "KeyDial" or (current & 0xF000) == 0x4000 and self.layer < 2
        if is_keydial and not self._asked_keydial:
            answer = QMessageBox.question(self, "A KeyDial Key", "This is one of KeyDial's keys: with another code, "
                                          "KeyDial no longer gets it (Set Up Pad again gives it back). Change it?")
            if answer != QMessageBox.StandardButton.Yes:
                return
            self._asked_keydial = True
        try:
            if self.target in (KNOB_RIGHT, KNOB_LEFT):
                self.pad.set_encoder(self.layer, 0, self.target == KNOB_RIGHT, code)
                self.codes[(self.layer, self.target)] = code
            else:
                key = self.model.key(self.target)
                self.pad.set_keycode(self.layer, key.row, key.col, code)
                self.codes[(self.layer, key.row, key.col)] = code
        except ViaError as exc:
            self.status.setText(f"Not written: {exc}")
            return
        self.status.setText(f"Written: {qmk_keycodes.name(code)[1]}")
        self._refresh()

    def _on_brightness(self, value: int) -> None:
        self._light(LIGHT_BRIGHTNESS, value)

    def _on_speed(self, value: int) -> None:
        self._light(LIGHT_SPEED, value)

    def _on_effect(self, index: int) -> None:
        self._light(LIGHT_EFFECT, index)

    def _pick_colour(self) -> None:
        start = self.colour.property("colour") or QColor("#3ab0ff")
        colour = QColorDialog.getColor(start, self, "The Pad's Lighting Colour")
        if colour.isValid():
            hue = max(0, colour.hsvHue()) * 255 // 359
            sat = colour.hsvSaturation()
            self._light(LIGHT_COLOUR, hue, sat)
            self._set_colour_button(hue, sat)

    def _set_colour_button(self, hue: int, sat: int) -> None:
        colour = QColor.fromHsv(hue * 359 // 255, sat, 255)
        self.colour.setProperty("colour", colour)
        swatch = QPixmap(18, 18)  # (the colour itself, as the button's picture)
        swatch.fill(colour)
        self.colour.setIcon(QIcon(swatch))
        self.colour.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)

    def _light(self, value_id: int, *data: int) -> None:
        try:
            self.pad.custom_set(LIGHTING_CHANNEL, value_id, *data)
            self._lighting_changed = True
        except ViaError as exc:
            self.status.setText(f"Not changed: {exc}")

    def undo_all(self) -> None:
        try:
            self.pad.restore(self.backup)
        except ViaError as exc:
            self.status.setText(f"Not undone: {exc}")
            return
        self.codes = self._read_codes()
        self.status.setText("Back as it was when this window opened")
        self._refresh()

    def done(self, result: int) -> None:
        if self._lighting_changed:
            try:
                self.pad.custom_save(LIGHTING_CHANNEL)  # (kept when the pad is unplugged)
            except ViaError:
                pass
        self.pad.close()
        super().done(result)
