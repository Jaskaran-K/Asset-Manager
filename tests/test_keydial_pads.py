"""KeyDial with the EPOMAKER EK21: its codes, setting it up and back (a pad in memory, never the real
one: conftest blocks finding it), catching its keys, its layouts, and the editor / dialogs for it."""

from __future__ import annotations

import json

import pytest
from PySide6.QtWidgets import QApplication

from core.keydial import document, pad_setup, presets, store
from core.keydial.engine import Engine
from core.keydial.hook_reader import LLKHF_EXTENDED, LLKHF_INJECTED, WM_KEYDOWN, WM_KEYUP, PadHookReader
from core.keydial.pads import EK21, SCAN_CODES, buttons_for, layer_tap, momentary
from core.keydial.profiles import ConfigError, load_config
from core.keydial.protocol import ButtonEvent, DialEvent
from core.keydial.via import ViaError, ViaPad


class MemoryPad:
    """An EK21's VIA side, in memory: as it came (a number pad, Fn = MO(2) / MO(3), the knob on volume)."""

    def __init__(self, model=EK21):
        self.matrix = model.matrix
        self.keys = {(layer, r, c): 0 for layer in range(4) for r in range(6) for c in range(6)}
        for key in model.keys:
            self.keys[(0, key.row, key.col)] = 0x0053 + key.row * 6 + key.col
            self.keys[(1, key.row, key.col)] = 0x0053 + key.row * 6 + key.col
        self.keys[(0, 0, 1)], self.keys[(1, 0, 1)] = momentary(2), momentary(3)
        self.encoders = {(layer, 0, cw): (0xA9 if cw else 0xAA) for layer in range(4) for cw in (True, False)}
        self.refuse = set()  # (positions that won't take a code: a broken write)
        self.held_now = set()
        self.closed = False
        self.custom = {(3, 1): [120], (3, 2): [12], (3, 3): [90], (3, 4): [170, 255]}  # (its lighting)
        self.saved_custom = []

    def keycode(self, layer, row, col):
        return self.keys[(layer, row, col)]

    def set_keycode(self, layer, row, col, code):
        if (layer, row, col) not in self.refuse:
            self.keys[(layer, row, col)] = code

    def encoder(self, layer, index, clockwise):
        return self.encoders[(layer, index, clockwise)]

    def set_encoder(self, layer, index, clockwise, code):
        self.encoders[(layer, index, clockwise)] = code

    def backup(self):
        data = b"".join(self.keys[(layer, r, c)].to_bytes(2, "big") for layer in range(4) for r in range(6) for c in range(6))
        return {"protocol": 12, "rows": 6, "cols": 6, "layers": 4, "keymap": data.hex(),
                "encoders": [[[self.encoders[(layer, 0, True)], self.encoders[(layer, 0, False)]]] for layer in range(4)]}

    def restore(self, saved):
        data = bytes.fromhex(saved["keymap"])
        n = 0
        for layer in range(4):
            for r in range(6):
                for c in range(6):
                    self.keys[(layer, r, c)] = int.from_bytes(data[n:n + 2], "big")
                    n += 2
        for layer, per in enumerate(saved["encoders"]):
            self.encoders[(layer, 0, True)], self.encoders[(layer, 0, False)] = per[0]

    def held(self):
        return set(self.held_now)

    def custom_get(self, channel, value_id, size=1):
        return bytes(self.custom[(channel, value_id)][:size])

    def custom_set(self, channel, value_id, *data):
        self.custom[(channel, value_id)] = list(data)

    def custom_save(self, channel):
        self.saved_custom.append(channel)

    def close(self):
        self.closed = True


# -- the pad and its codes ---------------------------------------------------------------------------------
def test_every_input_has_a_code_of_its_own_that_reaches_windows():
    codes = list(EK21.codes.values()) + list(EK21.knob_codes)
    assert len(codes) == len(set(codes)) == 23  # (20 keys, the knob's press, its two turns)
    assert all(code in SCAN_CODES for code in codes)
    scans = [SCAN_CODES[code] for code in codes]
    assert len(set(scans)) == 23
    assert set(EK21.button_ids) == set(EK21.codes) and "DIAL" in EK21.button_ids
    assert buttons_for("ek21") == EK21.button_ids and "K18" in buttons_for("kd100")


def test_the_fn_choices():
    app = EK21.codes["FN"]
    assert EK21.keycode_for("FN", 0, "keep") == momentary(2) == 0x5222  # (as it came: the pad's own)
    assert EK21.keycode_for("FN", 1, "keep") == momentary(3) == 0x5223
    assert EK21.keycode_for("FN", 0, "tap") == layer_tap(2, app) == 0x4265  # (tap: KeyDial's, hold: Fn)
    assert EK21.keycode_for("FN", 0, "all") == app
    assert EK21.keycode_for("N7", 0, "tap") == EK21.codes["N7"]


# -- setting it up, and back -----------------------------------------------------------------------------
def test_set_up_backs_up_first_writes_and_checks_and_restore_puts_it_back():
    pad = MemoryPad()
    before = pad.backup()
    info = pad_setup.set_up(EK21, "tap", pad=pad, base2="keydial")
    assert info["fn"] == "tap" and info["base2"] == "keydial" and pad_setup.original_backup(EK21).exists()
    assert json.loads(pad_setup.original_backup(EK21).read_text("utf-8"))["keymap"] == before["keymap"]
    for layer in (0, 1):
        assert pad.keycode(layer, 2, 0) == EK21.codes["N7"]
        assert pad.encoder(layer, 0, True) == EK21.knob_codes[0]
    assert pad.keycode(0, 0, 1) == layer_tap(2, EK21.codes["FN"]) and pad.keycode(1, 0, 1) == layer_tap(3, EK21.codes["FN"])
    assert pad.keys[(2, 2, 0)] == 0 and pad.encoder(2, 0, True) == 0xA9  # (the Fn layers: untouched)
    assert pad_setup.is_set_up(EK21, pad, "tap")
    pad_setup.set_up(EK21, "keep", pad=pad, base2="keydial")  # (set up again: the original backup stays as it came)
    assert json.loads(pad_setup.original_backup(EK21).read_text("utf-8"))["keymap"] == before["keymap"]
    pad_setup.restore(EK21, pad=pad)
    assert pad.backup() == before


def test_a_write_the_pad_doesnt_keep_is_reported():
    pad = MemoryPad()
    pad.refuse.add((0, 2, 0))
    with pytest.raises(pad_setup.PadSetupError, match="didn't keep 1"):
        pad_setup.set_up(EK21, "tap", pad=pad)


def test_no_pad_on_usb_is_said_plainly_and_restore_needs_a_backup():
    with pytest.raises(pad_setup.PadSetupError, match="USB"):
        pad_setup.set_up(EK21, "tap")
    with pytest.raises(pad_setup.PadSetupError, match="no backup"):
        pad_setup.restore(EK21, pad=MemoryPad())


def test_via_refuses_commands_keydial_doesnt_send():
    class Device:
        def write(self, data):
            self.sent = data
            return len(data)

        def read(self, size, timeout):
            return list(self.sent[1:5]) + [0] * 28

    pad = ViaPad.__new__(ViaPad)
    pad._dev = Device()
    for dangerous in (0x06, 0x0A, 0x0B):  # (reset the keymap, reset the pad's memory, jump to its bootloader)
        with pytest.raises(ViaError):
            pad._ask(dangerous)


def test_held_switches_are_read_from_the_right_bytes():
    from core.keydial.via import Matrix

    class Device:
        def write(self, data):
            return len(data)

        def read(self, size, timeout):  # (command, value id, row offset, then a byte a row)
            return [0x02, 0x03, 0x00, 0b000010, 0, 0b000001, 0, 0b000101, 0] + [0] * 23

    pad = ViaPad.__new__(ViaPad)
    pad._dev, pad.matrix = Device(), Matrix(6, 6, 4, 1)
    assert pad.held() == {(0, 1), (2, 0), (4, 0), (4, 2)}


# -- catching its keys ------------------------------------------------------------------------------------
def scan(key_id):
    return SCAN_CODES[EK21.codes[key_id]]


def press(reader, key_id, msg=WM_KEYDOWN, flags=0):
    code, extended = scan(key_id)
    return reader.take(msg, code, flags | (LLKHF_EXTENDED if extended else 0))


def test_the_hook_takes_only_the_pads_codes():
    events = []
    reader = PadHookReader(EK21, events.append)
    assert press(reader, "N7") and press(reader, "N8")
    assert press(reader, "N7")  # (Windows' key repeat: taken, not a second press)
    assert press(reader, "N8", WM_KEYUP) and press(reader, "N7", WM_KEYUP)
    assert events == [ButtonEvent("N7", True, "ek21"), ButtonEvent("N8", True, "ek21"),
                      ButtonEvent("N8", False, "ek21"), ButtonEvent("N7", False, "ek21")]
    assert press(reader, "FN") and press(reader, "FN", WM_KEYUP)  # (the Fn tap: an extended code)
    right, _ = SCAN_CODES[EK21.knob_codes[0]], None
    assert reader.take(WM_KEYDOWN, right[0], 0) and reader.take(WM_KEYUP, right[0], 0)
    assert events[-1] == DialEvent(1, "ek21")
    assert not reader.take(WM_KEYDOWN, 0x1E, 0)  # (an A from another keyboard: passes)
    assert not press(reader, "N9", flags=LLKHF_INJECTED)  # (a key KeyDial itself sent)
    reader._held.add("N1")
    reader.stop()
    assert events[-1] == ButtonEvent("N1", False, "ek21")  # (stopping lets go of anything held)


# -- layouts per pad ---------------------------------------------------------------------------------------
def test_every_starter_profile_has_an_ek21_layout():
    config = load_config(presets.starter_document())
    for profile in config.profiles:
        layout = profile.layout("ek21")
        assert layout.dial, profile.name
        assert len(layout.buttons) == len(EK21.button_ids), profile.name
    assert config.named("Default").layout("ek21").labels["N7"] == "7"
    maya = config.named("Maya").layout("ek21")
    assert maya.labels["ENTER"] == "Camera" and maya.labels["N0"] == "Ctrl"  # (the KD100's tall and wide keys)
    with pytest.raises(ConfigError, match="unknown key"):
        load_config({"profiles": [{"name": "Default", "pads": {"ek21": {"buttons": {"K1": "a"}}}}]})
    with pytest.raises(ConfigError, match="unknown pad"):
        load_config({"profiles": [{"name": "Default", "pads": {"nope": {}}}]})


def test_the_engine_uses_the_layout_of_the_pad_pressed():
    config = load_config(presets.starter_document())
    out = []

    class Out:
        def tap_combo(self, combo): out.append(("tap", combo))
        def press_combo(self, combo): out.append(("press", combo))
        def release_combo(self, combo): out.append(("release", combo))
        def scroll(self, dx, dy, modifiers=()): out.append(("scroll", dy, modifiers))

    engine = Engine(lambda: config, Out(), foreground=lambda: "maya.exe", notify=lambda m: None)
    engine.process(ButtonEvent("DIV", True, "ek21"))
    engine.process(ButtonEvent("DIV", False, "ek21"))
    assert out[-1] == ("tap", ("shift", "z"))  # (Maya's Redo, where the KD100 has it on K2)
    engine.process(ButtonEvent("N0", True, "ek21"))  # (Ctrl, held)
    engine.process(ButtonEvent("K6", True))  # (the KD100 at the same time: Move)
    engine.process(ButtonEvent("N0", False, "ek21"))
    assert out[-3:] == [("press", ("ctrl",)), ("tap", ("w",)), ("release", ("ctrl",))]
    engine.process(ButtonEvent("DIAL", True, "ek21"))  # (the knob's press: its next mode)
    engine.process(DialEvent(1, "ek21"))
    assert out[-1] == ("tap", ("alt", "period"))  # (Timeline)
    engine.process(DialEvent(1))  # (the KD100's dial is still on its first mode: Zoom)
    assert out[-1] == ("scroll", 1, ())


def test_profiles_from_before_the_ek21_get_its_layouts():
    old = presets.starter_document()
    old["starter"] = 2
    for profile in old["profiles"]:
        profile.pop("pads", None)
    old["profiles"].append({"name": "Krita", "apps": ["krita.exe"], "inherits": "Default", "buttons": {"K1": "e"},
                            "labels": {"K1": "Eraser"}})
    store.DATA_DIR.mkdir(parents=True, exist_ok=True)
    store.profiles_path().write_text(json.dumps(old), encoding="utf-8")
    doc, error = store.load_document()
    assert error is None and doc["starter"] == presets.STARTER_VERSION
    assert document.find(doc, "Maya")["pads"]["ek21"] == presets.preset_for("Maya")["pads"]["ek21"]
    krita = document.resolve(doc, "Krita", "ek21")
    assert krita["buttons"]["NUM"] == "e" and krita["labels"]["NUM"] == "Eraser"  # (its own KD100 key, moved over)
    assert krita["buttons"]["N7"] == "num7"  # (the rest: Default's EK21 number pad)
    assert (store.DATA_DIR / "profiles.starter-2.json").exists()


# -- the editor and the dialogs --------------------------------------------------------------------------------
@pytest.fixture
def service(qapp):
    from ui.keydial_app import KeyDialService

    class Reader:
        def __init__(self, *a, **k): pass
        def start(self): pass
        def stop(self): pass

    class Out:
        def __getattr__(self, name):
            return lambda *a, **k: None

    made = KeyDialService(reader_factory=Reader, output=Out(), start_device=False)
    yield made
    made.shutdown()


def test_the_editor_edits_the_ek21s_layout(qapp, service):
    from ui.keydial_editor import KeyDialWindow

    window = KeyDialWindow(service, None)
    window.select_profile("Maya")
    window.show_pad("ek21")
    assert window.device is window.devices["ek21"] and service.settings["editor_pad"] == "ek21"
    window.select("N7")
    assert window.key_over.text() == "THE 7 KEY" and window.key_title.text() == "Select"  # (the KD100's K5)
    window.key_editor.keys_field.set_combo("g", announce=True)
    window.save_now()
    saved = json.loads(store.profiles_path().read_text("utf-8"))
    assert document.find(saved, "Maya")["pads"]["ek21"]["buttons"]["N7"] == "g"
    assert document.find(saved, "Maya")["buttons"]["K5"] == "q"  # (the KD100's layout: unchanged)
    window.select("DIAL")
    assert window.dial_title.text() == "Knob Modes"
    service.device_worker.button.emit("K3", True, "kd100")  # (pressed on the KD100: hardly shown here)
    QApplication.processEvents()
    window.show_pad("kd100")
    window.select("K16")
    assert window.key_title.text() == "Camera"
    window.grab()
    window.allow_close = True
    window.close()
    window.deleteLater()


def test_set_up_and_restore_through_the_service(qapp, service, monkeypatch):
    pad = MemoryPad()
    monkeypatch.setattr(pad_setup, "open_pad", lambda model, opener=None: pad)
    service.set_up_pad("ek21", "tap")
    assert service.pad_info("ek21")["fn"] == "tap" and store.load_settings()["pads"]["ek21"]["fn"] == "tap"
    assert pad.keycode(0, 2, 0) == EK21.codes["N7"]
    assert service.pad_status("ek21") == ("EK21 ready (wireless, or unplugged)", True)
    service.restore_pad("ek21")
    assert service.pad_info("ek21") is None and pad.keycode(0, 2, 0) != EK21.codes["N7"]


def test_the_pad_dialogs(qapp, service, monkeypatch):
    from ui.keydial_pad_setup import CheckKeysDialog, PadDialog, SetUpPadDialog

    setup = SetUpPadDialog(service, EK21)
    assert setup.fn_choice() == "tap" and not setup.go.isEnabled()  # (no pad on USB here)
    setup.grab()
    setup.deleteLater()
    pad = MemoryPad()
    check = CheckKeysDialog(service, EK21, via_pad=pad)
    pad.held_now = {(2, 0), (2, 1), (2, 2), (2, 3)}  # (7, 8, 9 and + held together)
    check._poll()
    assert check.most == 4 and check.rows["now"].text().startswith("4:")
    pad.held_now = set()
    check._poll()
    service.dial_turned.emit(1, "ek21")
    service.dial_turned.emit(-1, "ek21")
    assert check.rows["turns"].text() == "both ways" and check.rows["keys"].text() == "4 of 20"
    check.grab()
    check.accept()
    assert pad.closed
    monkeypatch.setattr(pad_setup, "open_pad", lambda model, opener=None: MemoryPad())
    service.set_up_pad("ek21", "keep")
    dialog = PadDialog(service, EK21)
    dialog.grab()
    dialog.deleteLater()


# -- the pad's second base layer, KeyDial layers, Show Layout, and the VIA editor -------------------------------
def test_layer_1_can_stay_a_plain_number_pad():
    pad = MemoryPad()
    stock = pad.backup()
    info = pad_setup.set_up(EK21, "tap", pad=pad)  # (layer 1: a plain number pad is the default)
    assert info["base2"] == "numpad"
    assert pad.keycode(0, 2, 0) == EK21.codes["N7"]
    assert pad.keycode(1, 2, 0) == pad_setup.layer_from_backup(stock, 1)[0][(2, 0)]  # (its own 7 again)
    assert pad.keycode(1, 0, 1) == momentary(3) and pad.encoder(1, 0, True) == 0xA9  # (Fn and the knob: as it came)
    pad_setup.set_up(EK21, "tap", pad=pad, base2="keydial")
    assert pad.keycode(1, 2, 0) == EK21.codes["N7"]
    pad_setup.set_up(EK21, "tap", pad=pad, base2="numpad")  # (and back: from the original backup)
    assert pad.keycode(1, 2, 0) == pad_setup.layer_from_backup(stock, 1)[0][(2, 0)]


def test_keydial_layers_hold_toggle_and_switch_per_pad():
    doc = presets.starter_document()
    document.set_button(doc, "Default", "N0", {"layer": 2}, "Layer 2", "ek21")
    document.set_button(doc, "Default", "DOT", {"layer": 3, "mode": "toggle"}, "", "ek21")
    document.set_button(doc, "Default", "N7", "f9", "Vertex", "ek21", 2)
    document.set_button(doc, "Default", "N7", "f10", "Edge", "ek21", 3)
    resolved = document.resolve(doc, "Default", "ek21", 2)
    assert resolved["buttons"]["N7"] == "f9" and resolved["buttons"]["N8"] == "num8" and resolved["own"] == {"N7"}
    config = load_config(doc)
    out, states = [], []

    class Out:
        def tap_combo(self, combo): out.append(combo)

    engine = Engine(lambda: config, Out(), foreground=lambda: "notepad.exe", notify=lambda m: None,
                    on_state=lambda *a: states.append(a[0]))

    def tap(button, pad="ek21"):
        engine.process(ButtonEvent(button, True, pad))
        engine.process(ButtonEvent(button, False, pad))

    tap("N7")
    engine.process(ButtonEvent("N0", True, "ek21"))  # (Layer 2, held)
    tap("N7")
    tap("N8")  # (not on layer 2: layer 1's)
    tap("K1", "kd100")  # (the KD100 stays on its layer 1)
    engine.process(ButtonEvent("N0", False, "ek21"))
    tap("N7")
    tap("DOT")  # (Layer 3, until pressed again)
    tap("N7")
    tap("DOT")
    tap("N7")
    assert out == [("num7",), ("f9",), ("num8",), ("esc",), ("num7",), ("f10",), ("num7",)]
    assert any(state.endswith("Layer 2") for state in states) and engine.layer("ek21") == 1


def test_show_layout_while_held_or_until_pressed_again():
    doc = presets.starter_document()
    document.set_button(doc, "Default", "FN", {"show_layout": "this"}, "Layout", "ek21")
    document.set_button(doc, "Default", "K4", {"show_layout": "both", "mode": "toggle"}, "Layout")
    config = load_config(doc)
    shown = []
    engine = Engine(lambda: config, object(), foreground=lambda: "notepad.exe", notify=lambda m: None,
                    on_overlay=lambda show, pad: shown.append((show, pad)))
    engine.process(ButtonEvent("FN", True, "ek21"))
    engine.process(ButtonEvent("FN", False, "ek21"))
    for _ in range(2):
        engine.process(ButtonEvent("K4", True))
        engine.process(ButtonEvent("K4", False))
    assert shown == [(True, "ek21"), (False, "ek21"), (True, "both"), (False, "both")]
    with pytest.raises(ConfigError):
        load_config({"profiles": [{"name": "Default", "dial": [{"name": "M", "cw": {"layer": 2}}]}]})


def test_keycode_names():
    from core.keydial.qmk_keycodes import categories, name

    assert name(0x5222) == ("MO(2)", "Layer 2 while held")
    assert name(0x5201)[0] == "TO(1)" and name(0x7E00)[0] == "2.4G" and name(0x7824)[0] == "Hue -"
    assert name(layer_tap(2, EK21.codes["FN"]))[1] == "Tap: KeyDial; hold: layer 2"
    assert name(0x0104)[0] == "Ctrl+A" and name(0x005F)[0] == "Num 7" and name(EK21.codes["TAB"])[0] == "KeyDial"
    groups = dict(categories())
    assert any(code == 0x5223 for code, _l, _t in groups["Layers"]) and len(groups["EK21 (wireless, battery)"]) == 11


def test_the_editors_layer_tabs(qapp, service):
    from ui.keydial_editor import KeyDialWindow

    window = KeyDialWindow(service, None)
    window.select_profile("Maya")
    window.show_pad("ek21")
    window.show_layer(2)
    window.select("N7")
    assert window.same_box.text() == "Same as Layer 1" and window.same_box.isChecked()
    window.key_editor.keys_field.set_combo("ctrl+e", announce=True)
    window.save_now()
    saved = json.loads(store.profiles_path().read_text("utf-8"))
    assert document.find(saved, "Maya")["pads"]["ek21"]["layers"]["2"]["buttons"]["N7"] == "ctrl+e"
    assert window.device._labels["N8"][2]  # (layer 1's, shown as inherited)
    window.select("N0")
    window.key_editor.picker.buttons["layer"].click()
    assert window.key_editor.spec() == {"layer": 2, "mode": "hold"}
    window.key_editor.picker.buttons["show_layout"].click()
    assert window.key_editor.spec() == {"show_layout": "this", "mode": "hold"}
    window.show_layer(1)
    window.allow_close = True
    window.close()
    window.deleteLater()


def test_the_layout_overlay(qapp, service):
    from ui.keydial_overlay import LayoutOverlay
    from PySide6.QtCore import Qt

    service.engine._foreground = lambda: "notepad.exe"  # (not whatever is in front on this PC)
    overlay = LayoutOverlay(service)
    assert overlay.windowFlags() & Qt.WindowType.WindowDoesNotAcceptFocus
    overlay.show_pads("ek21")
    assert overlay.views["ek21"].isVisibleTo(overlay) and not overlay.views["kd100"].isVisibleTo(overlay)
    assert overlay.title.text() == "Default" and overlay.views["ek21"]._labels["N7"][0] == "7"
    service.button_event.emit("N7", True, "ek21")
    assert "N7" in overlay.views["ek21"]._pressed
    overlay.show_pads("both")
    assert overlay.views["kd100"].isVisibleTo(overlay) and overlay.width() > 800
    overlay.grab()
    overlay.hide()
    overlay.deleteLater()


def test_the_via_editor(qapp, service, monkeypatch):
    from ui import keydial_via_editor
    from ui.keydial_via_editor import KNOB_RIGHT, ViaEditorDialog

    pad = MemoryPad()
    pad_setup.set_up(EK21, "tap", pad=pad)
    editor = ViaEditorDialog(service, EK21, pad)
    assert editor.layer == 2 and editor.brightness.value() == 120 and editor.effect.currentIndex() == 12
    editor.pick("N4")
    editor.write(0x7E00)  # (Fn + 4: 2.4G)
    assert pad.keycode(2, 3, 0) == 0x7E00 and editor.view._labels["N4"][0] == "2.4G"
    editor.pick(KNOB_RIGHT)
    editor.write(0x7827)
    assert pad.encoder(2, 0, True) == 0x7827
    editor.layer = 0
    editor.pick("N7")  # (a KeyDial key: asked first)

    class _No:
        StandardButton = keydial_via_editor.QMessageBox.StandardButton

        @staticmethod
        def question(*_a, **_k):
            return keydial_via_editor.QMessageBox.StandardButton.No

    monkeypatch.setattr(keydial_via_editor, "QMessageBox", _No)
    editor.write(0x0004)
    assert pad.keycode(0, 2, 0) == EK21.codes["N7"]
    editor.brightness.setValue(60)
    assert pad.custom[(3, 1)] == [60]
    editor.undo_all()
    assert pad.keycode(2, 3, 0) != 0x7E00 and pad.encoder(2, 0, True) == 0xA9  # (as when the editor opened)
    editor.grab()
    editor.accept()
    assert pad.saved_custom == [3] and pad.closed
