"""The pads KeyDial knows besides the Huion KD100: what they are, how they're laid out, and the codes
KeyDial gives their keys.

The EPOMAKER EK21 is an ordinary keyboard (a number pad with a knob) that VIA can reprogram. KeyDial
sets each of its keys to a code no normal keyboard sends, then catches those codes before any app
sees them (core.keydial.hook_reader). The codes below were checked on the user's EK21 (2026-11-26):
each arrives with a press and a release of its own. LANG1 / LANG2 (only ever a release), and
International 7-9, Execute, Help, Undo, Cut, Copy, Paste and the like (nothing at all) didn't.

Key ids are the profiles' button names for the pad ("DIAL" is the knob's press, as on the KD100).
"""
from __future__ import annotations

from dataclasses import dataclass, field

from .via import Matrix

# QMK keycodes (basic ones: the same in every QMK version) -> the Windows scan code they arrive as
F13, F14, F15, F16, F17, F18, F19, F20, F21, F22, F23, F24 = range(0x68, 0x74)
KP_EQUAL, KP_COMMA = 0x67, 0x85
INT1, INT2, INT3, INT4, INT5, INT6 = range(0x87, 0x8D)
LANG3, LANG4 = 0x92, 0x93
APPLICATION = 0x65
SCAN_CODES = {  # (keycode -> (scan code, extended))
    F13: (0x64, False), F14: (0x65, False), F15: (0x66, False), F16: (0x67, False), F17: (0x68, False),
    F18: (0x69, False), F19: (0x6A, False), F20: (0x6B, False), F21: (0x6C, False), F22: (0x6D, False),
    F23: (0x6E, False), F24: (0x76, False), KP_EQUAL: (0x59, False), KP_COMMA: (0x7E, False),
    INT1: (0x73, False), INT2: (0x70, False), INT3: (0x7D, False), INT4: (0x79, False), INT5: (0x7B, False),
    INT6: (0x5C, False), LANG3: (0x78, False), LANG4: (0x77, False), APPLICATION: (0x5D, True),
}


def layer_tap(layer: int, keycode: int) -> int:
    """QMK's LT(layer, key): tapped, the key; held, the layer."""
    return 0x4000 | (layer & 0xF) << 8 | keycode & 0xFF


def momentary(layer: int) -> int:
    """QMK's MO(layer)."""
    return 0x5220 | layer & 0x1F


@dataclass(frozen=True)
class PadKey:
    id: str
    printed: str  # (the legend on the keycap)
    row: int  # (its place in the pad's switch matrix)
    col: int
    x: float  # (where it is, in key widths, for the editor's picture)
    y: float
    w: float = 1.0
    h: float = 1.0


@dataclass(frozen=True)
class PadModel:
    id: str
    name: str
    vendor_id: int
    product_id: int
    matrix: Matrix
    keys: tuple[PadKey, ...]
    codes: dict  # key id -> QMK keycode KeyDial gives it
    knob_codes: tuple[int, int]  # (turned right, turned left)
    fn_key: str = ""  # (the key that's Fn, and its layers: KeyDial's layer -> Fn layer)
    fn_layers: dict = field(default_factory=dict)
    keydial_layers: tuple[int, ...] = (0,)

    def key(self, key_id: str) -> PadKey:
        return next(k for k in self.keys if k.id == key_id)

    @property
    def button_ids(self) -> tuple[str, ...]:
        return tuple(k.id for k in self.keys)

    def scan_to_button(self) -> dict:
        """(scan code, extended) -> key id, plus the knob's turns as "+1" / "-1"."""
        table = {SCAN_CODES[code]: key_id for key_id, code in self.codes.items()}
        table[SCAN_CODES[self.knob_codes[0]]] = "+1"
        table[SCAN_CODES[self.knob_codes[1]]] = "-1"
        return table

    def keycode_for(self, key_id: str, layer: int, fn: str) -> int:
        """The code KeyDial writes for a key on one of its layers. fn: "keep" (A: Fn stays Fn),
        "tap" (B: tap for KeyDial, hold for Fn) or "all" (C: KeyDial only)."""
        code = self.codes[key_id]
        if key_id == self.fn_key:
            if fn == "keep":
                return momentary(self.fn_layers[layer])
            if fn == "tap":
                return layer_tap(self.fn_layers[layer], code)
        return code


EK21 = PadModel(
    id="ek21", name="EPOMAKER EK21", vendor_id=0x36B0, product_id=0x3066,
    matrix=Matrix(rows=6, cols=6, layers=4, encoders=1),
    keys=(
        PadKey("DIAL", "Knob", 0, 5, 0, 0), PadKey("FN", "Fn", 0, 1, 1, 0), PadKey("TAB", "Tab", 0, 2, 2, 0),
        PadKey("BACK", "Back", 0, 4, 3, 0),
        PadKey("NUM", "Num", 1, 0, 0, 1.25), PadKey("DIV", "/", 1, 1, 1, 1.25), PadKey("MUL", "*", 1, 2, 2, 1.25),
        PadKey("SUB", "-", 1, 3, 3, 1.25),
        PadKey("N7", "7", 2, 0, 0, 2.25), PadKey("N8", "8", 2, 1, 1, 2.25), PadKey("N9", "9", 2, 2, 2, 2.25),
        PadKey("ADD", "+", 2, 3, 3, 2.25, 1, 2),
        PadKey("N4", "4", 3, 0, 0, 3.25), PadKey("N5", "5", 3, 1, 1, 3.25), PadKey("N6", "6", 3, 2, 2, 3.25),
        PadKey("N1", "1", 4, 0, 0, 4.25), PadKey("N2", "2", 4, 2, 1, 4.25), PadKey("N3", "3", 4, 3, 2, 4.25),
        PadKey("ENTER", "Enter", 5, 2, 3, 4.25, 1, 2),
        PadKey("N0", "0", 5, 0, 0, 5.25, 2, 1), PadKey("DOT", ".", 5, 1, 2, 5.25),
    ),
    codes={"FN": APPLICATION, "TAB": F13, "BACK": F14, "DIAL": F15, "NUM": F16, "DIV": F17, "MUL": F18, "SUB": F19,
           "N7": F20, "N8": F21, "N9": F22, "ADD": F23, "N4": F24, "N5": KP_EQUAL, "N6": KP_COMMA, "N1": INT1,
           "N2": INT2, "N3": INT3, "ENTER": INT4, "N0": INT5, "DOT": INT6},
    knob_codes=(LANG4, LANG3),
    fn_key="FN", fn_layers={0: 2, 1: 3},  # (layer 1 is the pad's other base layer: Fn+9 swaps them)
    keydial_layers=(0, 1),
)

# The EK21's lighting (Epomaker's VIA definition: QMK's RGB matrix, VIA channel 3)
LIGHTING_CHANNEL = 3
LIGHT_BRIGHTNESS, LIGHT_EFFECT, LIGHT_SPEED, LIGHT_COLOUR = 1, 2, 3, 4
LIGHT_BRIGHTNESS_MAX = 255  # (QMK's top: Epomaker's definition says 200, but the pad goes higher)
EK21_EFFECTS = (
    "None", "Solid Colour", "Alphas Mods", "Gradient Up Down", "Gradient Left Right", "Breathing", "Band Saturation",
    "Band Value", "Band Pinwheel Saturation", "Band Pinwheel Value", "Band Spiral Saturation", "Band Spiral Value",
    "Cycle All", "Cycle Left Right", "Cycle Up Down", "Cycle Out In", "Cycle Out In Dual", "Rainbow Moving Chevron",
    "Cycle Pinwheel", "Cycle Spiral", "Dual Beacon", "Rainbow Beacon", "Rainbow Pinwheels", "Flower Blooming",
    "Raindrops", "Jellybean Raindrops", "Hue Breathing", "Hue Pendulum", "Hue Wave", "Pixel Flow", "Digital Rain",
    "Solid Reactive", "Solid Reactive Wide", "Solid Reactive Multiwide", "Solid Reactive Cross",
    "Solid Reactive Multicross", "Solid Reactive Nexus", "Solid Reactive Multinexus", "Splash", "Multisplash",
    "Solid Splash", "Solid Multisplash", "Starlight", "Starlight Dual Hue", "Starlight Dual Saturation", "Riverflow",
)
EK21_LAYER_NAMES = ("Base", "Base 2 (Fn + 9)", "Fn", "Fn on Base 2")

PADS = {EK21.id: EK21}
KD100 = "kd100"  # (the Huion KD100: core.keydial.protocol / device)
ALL_PADS = (KD100, EK21.id)


def buttons_for(pad: str) -> tuple[str, ...]:
    from .protocol import ALL_BUTTONS

    return ALL_BUTTONS if pad == KD100 else PADS[pad].button_ids
