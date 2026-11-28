"""QMK keycodes (VIA protocol 12, QMK 0.19 and later) as KeyDial's VIA editor shows and offers them.

name(code) gives a short label for any code (what's drawn on the key) and a longer title; CATEGORIES
lists what the editor offers, group by group, like VIA's own tabs.
"""
from __future__ import annotations

from typing import Optional

from .pads import EK21, SCAN_CODES

KC_NO, KC_TRANSPARENT = 0x0000, 0x0001

_BASIC = {code: chr(ord("A") + code - 0x04) for code in range(0x04, 0x1E)}
_BASIC.update({0x1E + n: str((n + 1) % 10) for n in range(10)})
_BASIC.update({
    0x28: "Enter", 0x29: "Esc", 0x2A: "Backspace", 0x2B: "Tab", 0x2C: "Space", 0x2D: "-", 0x2E: "=", 0x2F: "[",
    0x30: "]", 0x31: "\\", 0x33: ";", 0x34: "'", 0x35: "`", 0x36: ",", 0x37: ".", 0x38: "/", 0x39: "Caps Lock",
    0x46: "Print Screen", 0x47: "Scroll Lock", 0x48: "Pause", 0x49: "Insert", 0x4A: "Home", 0x4B: "Page Up",
    0x4C: "Delete", 0x4D: "End", 0x4E: "Page Down", 0x4F: "Right", 0x50: "Left", 0x51: "Down", 0x52: "Up",
    0x65: "Menu",
})
_BASIC.update({0x3A + n: f"F{n + 1}" for n in range(12)})
_BASIC.update({0x68 + n: f"F{n + 13}" for n in range(12)})
_MODIFIERS = {0xE0: "Left Ctrl", 0xE1: "Left Shift", 0xE2: "Left Alt", 0xE3: "Left Win", 0xE4: "Right Ctrl",
              0xE5: "Right Shift", 0xE6: "Right Alt", 0xE7: "Right Win"}
_NUMPAD = {0x53: "Num Lock", 0x54: "Num /", 0x55: "Num *", 0x56: "Num -", 0x57: "Num +", 0x58: "Num Enter",
           0x59: "Num 1", 0x5A: "Num 2", 0x5B: "Num 3", 0x5C: "Num 4", 0x5D: "Num 5", 0x5E: "Num 6", 0x5F: "Num 7",
           0x60: "Num 8", 0x61: "Num 9", 0x62: "Num 0", 0x63: "Num .", 0x67: "Num ="}
_MEDIA = {0xA8: "Mute", 0xA9: "Volume Up", 0xAA: "Volume Down", 0xAB: "Next Track", 0xAC: "Previous Track",
          0xAD: "Stop", 0xAE: "Play / Pause", 0xB1: "Mail", 0xB2: "Calculator", 0xB3: "My Computer",
          0xB4: "Web Search", 0xB5: "Web Home", 0xB6: "Web Back", 0xB7: "Web Forward", 0xB9: "Web Refresh",
          0xBD: "Screen Brighter", 0xBE: "Screen Dimmer"}
_LIGHTING = {0x7820: "Light On / Off", 0x7821: "Next Effect", 0x7822: "Previous Effect", 0x7823: "Hue +",
             0x7824: "Hue -", 0x7825: "Saturation +", 0x7826: "Saturation -", 0x7827: "Brightness +",
             0x7828: "Brightness -", 0x7829: "Effect Speed +", 0x782A: "Effect Speed -"}
# The EK21's own (Epomaker's VIA definition, customKeycodes, in order from QK_KB_0 = 0x7E00)
_EK21_CUSTOM = ["2.4G", "Bluetooth 1", "Bluetooth 2", "Bluetooth 3", "USB", "Battery", "Win Lock",
                "6-Key / All Keys", "Pad Light On / Off", "Reset (hold)", "Debounce"]
_EK21_TITLES = ["Use 2.4G (the receiver)", "Use Bluetooth channel 1", "Use Bluetooth channel 2",
                "Use Bluetooth channel 3", "Use the USB cable", "Show the battery level", "Lock the Windows key",
                "Switch between 6 keys and every key at once", "The pad's lighting on or off",
                "Reset the pad (hold it)", "How many times a key press is checked"]
_LAYER_KINDS = ((0x5200, "TO", "Switch to layer {n}"), (0x5220, "MO", "Layer {n} while held"),
                (0x5240, "DF", "Make layer {n} the base"), (0x5260, "TG", "Layer {n} on / off"),
                (0x5280, "OSL", "Layer {n} for the next key"), (0x52C0, "TT", "Layer {n}: hold, or tap to lock"))
_MOD_NAMES = ((0x01, "Ctrl"), (0x02, "Shift"), (0x04, "Alt"), (0x08, "Win"))


def _keydial_names() -> dict[int, tuple[str, str]]:
    names = {}
    for key_id, code in EK21.codes.items():
        printed = EK21.key(key_id).printed
        names[code] = ("KeyDial", f"KeyDial's code for the {printed} key" if key_id != "DIAL" else "KeyDial's code for the knob's press")
    names[EK21.knob_codes[0]] = ("KeyDial", "KeyDial's code for the knob turned right")
    names[EK21.knob_codes[1]] = ("KeyDial", "KeyDial's code for the knob turned left")
    return names


_KEYDIAL = _keydial_names()


def _basic_name(code: int) -> Optional[str]:
    return _BASIC.get(code) or _MODIFIERS.get(code) or _NUMPAD.get(code) or _MEDIA.get(code)


def name(code: int) -> tuple[str, str]:
    """(short label, title) for a keycode."""
    if code == KC_NO:
        return "", "Nothing"
    if code == KC_TRANSPARENT:
        return "Trans", "Transparent: what the layer below does"
    if code in _KEYDIAL:
        return _KEYDIAL[code]
    basic = _basic_name(code)
    if basic:
        return basic, basic
    if code in _LIGHTING:
        return _LIGHTING[code], f"Lighting: {_LIGHTING[code]}"
    if 0x7E00 <= code < 0x7E00 + 32:
        index = code - 0x7E00
        if index < len(_EK21_CUSTOM):
            return _EK21_CUSTOM[index], _EK21_TITLES[index]
        return f"EK21 #{index}", f"The EK21's own key #{index}"
    for base, short, title in _LAYER_KINDS:
        if base <= code < base + 0x20:
            n = code - base
            return f"{short}({n})", title.format(n=n)
    if 0x4000 <= code < 0x5000:  # (LT: tap for a key, hold for a layer)
        layer, key = (code >> 8) & 0xF, code & 0xFF
        tap = name(key)[0] or "nothing"
        return f"LT({layer})", f"Tap: {tap}; hold: layer {layer}"
    if 0x0100 <= code < 0x2000:  # (a key with modifiers held: LCTL(kc)...)
        mods = (code >> 8) & 0x1F
        held = [label for bit, label in _MOD_NAMES if mods & bit]
        key = name(code & 0xFF)[0] or "?"
        text = "+".join(held + [key])
        return text, ("Right " if mods & 0x10 else "") + text
    return f"{code:#06x}", f"Code {code:#06x}"


def categories(layers: int = 4) -> list[tuple[str, list[tuple[int, str, str]]]]:
    """What the editor offers: (group, [(code, label, title)])."""
    def entries(table: dict) -> list[tuple[int, str, str]]:
        return [(code, label, label) for code, label in table.items()]

    layer_codes = []
    for base, short, title in _LAYER_KINDS[:4]:
        layer_codes += [(base + n, f"{short}({n})", title.format(n=n)) for n in range(layers)]
    return [
        ("Basic", [(KC_NO, "Nothing", "Nothing"), (KC_TRANSPARENT, "Transparent", name(KC_TRANSPARENT)[1])]
         + entries(_BASIC) + entries(_MODIFIERS)),
        ("Number Pad", entries(_NUMPAD)),
        ("Media", entries(_MEDIA)),
        ("Layers", layer_codes),
        ("Lighting", [(code, label, f"Lighting: {label}") for code, label in _LIGHTING.items()]),
        ("EK21 (wireless, battery)", [(0x7E00 + n, label, _EK21_TITLES[n]) for n, label in enumerate(_EK21_CUSTOM)]),
    ]


def keydial_code(key_id: str) -> int:
    """KeyDial's code for an EK21 key (the KeyDial tab gives a key back its KeyDial code)."""
    return EK21.codes[key_id]


__all__ = ["KC_NO", "KC_TRANSPARENT", "SCAN_CODES", "categories", "keydial_code", "name"]
