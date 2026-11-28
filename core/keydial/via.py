"""Talking to a VIA keypad (QMK's raw HID channel, usage page FF60), the way the VIA app does: read
and write its keymap and knob, read which switches are held. KeyDial uses it to set up a pad (the
EPOMAKER EK21) and to give it its own keys back.

Only the commands below are ever sent. Commands that reset the pad's memory, jump to its bootloader
or change its firmware settings are refused here, so a mistake can't wipe or brick it.

A pad is only opened by its exact USB vendor and product id: other VIA keyboards (the user's main
keyboard has the same channel) are never touched.
"""
from __future__ import annotations

import json
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

try:
    import hid
except ImportError:  # (reported by the caller: no pad found)
    hid = None

USAGE_PAGE, USAGE = 0xFF60, 0x61
REPORT = 32

GET_PROTOCOL = 0x01
GET_KEYBOARD_VALUE = 0x02
GET_KEYCODE = 0x04
SET_KEYCODE = 0x05
GET_LAYER_COUNT = 0x11
GET_BUFFER = 0x12
SET_BUFFER = 0x13
GET_ENCODER = 0x14
SET_ENCODER = 0x15
CUSTOM_SET, CUSTOM_GET, CUSTOM_SAVE = 0x07, 0x08, 0x09  # (the pad's own settings: its lighting)
SWITCH_MATRIX_STATE = 0x03  # (a keyboard value)
ALLOWED = {GET_PROTOCOL, GET_KEYBOARD_VALUE, GET_KEYCODE, SET_KEYCODE, GET_LAYER_COUNT, GET_BUFFER, SET_BUFFER,
           GET_ENCODER, SET_ENCODER, CUSTOM_SET, CUSTOM_GET, CUSTOM_SAVE}
# (never: 0x06 reset the keymap, 0x0A reset the pad's memory, 0x0B jump to its bootloader)


class ViaError(RuntimeError):
    pass


def find(vendor_id: int, product_id: int) -> Optional[bytes]:
    """The pad's VIA channel, if it's plugged in (by USB: VIA doesn't work over 2.4G or Bluetooth)."""
    if hid is None:
        return None
    for info in hid.enumerate(vendor_id, product_id):
        if info["usage_page"] == USAGE_PAGE and info["usage"] == USAGE:
            return info["path"]
    return None


@dataclass(frozen=True)
class Matrix:
    rows: int
    cols: int
    layers: int
    encoders: int


class ViaPad:
    """An open VIA channel. Use as a context manager."""

    def __init__(self, path: bytes, matrix: Matrix) -> None:
        self.matrix = matrix
        self._dev = hid.device()
        self._dev.open_path(path)

    def __enter__(self) -> "ViaPad":
        return self

    def __exit__(self, *_exc) -> None:
        self.close()

    def close(self) -> None:
        try:
            self._dev.close()
        except Exception:
            pass

    # -- the protocol ------------------------------------------------------------------------------
    def _ask(self, *data: int) -> bytes:
        if data[0] not in ALLOWED:
            raise ViaError(f"command {data[0]:#x} isn't one KeyDial sends")
        packet = bytes(data) + bytes(REPORT - len(data))
        self._dev.write(b"\x00" + packet)
        reply = bytes(self._dev.read(REPORT, 1000))
        if not reply or reply[0] != data[0]:
            raise ViaError(f"no answer to command {data[0]:#x}" if not reply else f"unexpected answer {reply[:4].hex()}")
        return reply

    def protocol(self) -> int:
        return int.from_bytes(self._ask(GET_PROTOCOL)[1:3], "big")

    def layer_count(self) -> int:
        return self._ask(GET_LAYER_COUNT)[1]

    def keycode(self, layer: int, row: int, col: int) -> int:
        return int.from_bytes(self._ask(GET_KEYCODE, layer, row, col)[4:6], "big")

    def set_keycode(self, layer: int, row: int, col: int, code: int) -> None:
        reply = self._ask(SET_KEYCODE, layer, row, col, code >> 8, code & 0xFF)
        if int.from_bytes(reply[4:6], "big") != code:
            raise ViaError(f"the pad didn't take {code:#06x} at layer {layer}, {row},{col}")

    def encoder(self, layer: int, index: int, clockwise: bool) -> int:
        return int.from_bytes(self._ask(GET_ENCODER, layer, index, int(clockwise))[4:6], "big")

    def set_encoder(self, layer: int, index: int, clockwise: bool, code: int) -> None:
        self._ask(SET_ENCODER, layer, index, int(clockwise), code >> 8, code & 0xFF)

    def custom_get(self, channel: int, value_id: int, size: int = 1) -> bytes:
        """One of the pad's own settings (VIA's "custom" menus: channel 3 is QMK's RGB matrix lighting)."""
        return self._ask(CUSTOM_GET, channel, value_id)[3:3 + size]

    def custom_set(self, channel: int, value_id: int, *data: int) -> None:
        self._ask(CUSTOM_SET, channel, value_id, *data)

    def custom_save(self, channel: int) -> None:
        """Keep the settings changed with custom_set when the pad is unplugged."""
        self._ask(CUSTOM_SAVE, channel)

    def keymap_bytes(self) -> bytes:
        """The whole keymap (every layer), as the pad stores it."""
        m = self.matrix
        size = m.layers * m.rows * m.cols * 2
        out = bytearray()
        while len(out) < size:
            n = min(28, size - len(out))
            reply = self._ask(GET_BUFFER, len(out) >> 8, len(out) & 0xFF, n)
            out += reply[4:4 + n]
        return bytes(out)

    def write_keymap_bytes(self, data: bytes) -> None:
        offset = 0
        while offset < len(data):
            chunk = data[offset:offset + 28]
            self._ask(SET_BUFFER, offset >> 8, offset & 0xFF, len(chunk), *chunk)
            offset += len(chunk)

    def held(self) -> set[tuple[int, int]]:
        """The (row, column) of every switch held now (VIA's key tester)."""
        reply = self._ask(GET_KEYBOARD_VALUE, SWITCH_MATRIX_STATE, 0)  # (0: from the first row on)
        m = self.matrix
        per_row = (m.cols + 7) // 8
        held = set()
        for row in range(m.rows):  # (after the command, the value id and the row offset: a byte or more a row)
            bits = int.from_bytes(reply[3 + row * per_row:3 + (row + 1) * per_row], "big")
            for col in range(m.cols):
                if bits >> col & 1:
                    held.add((row, col))
        return held

    # -- backup / restore -----------------------------------------------------------------------
    def backup(self) -> dict:
        m = self.matrix
        encoders = [[[self.encoder(layer, index, cw) for cw in (True, False)] for index in range(m.encoders)]
                    for layer in range(m.layers)]
        return {"protocol": self.protocol(), "rows": m.rows, "cols": m.cols, "layers": m.layers,
                "keymap": self.keymap_bytes().hex(), "encoders": encoders, "saved": time.strftime("%Y-%m-%d %H:%M:%S")}

    def restore(self, saved: dict) -> None:
        m = self.matrix
        if (saved["rows"], saved["cols"], saved["layers"]) != (m.rows, m.cols, m.layers):
            raise ViaError("that backup is from a different pad layout")
        self.write_keymap_bytes(bytes.fromhex(saved["keymap"]))
        for layer, per_encoder in enumerate(saved["encoders"]):
            for index, (cw, ccw) in enumerate(per_encoder):
                self.set_encoder(layer, index, True, cw)
                self.set_encoder(layer, index, False, ccw)


def save_backup(saved: dict, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(saved, indent=1), encoding="utf-8")


def load_backup(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))
