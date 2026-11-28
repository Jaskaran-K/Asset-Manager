"""Setting a VIA pad up for KeyDial, and giving it its own keys back (over USB).

set_up() backs the pad up first (the very first backup is kept for good as "<pad>-original.json";
each setup also keeps a dated one), writes KeyDial's codes on the pad's base layers (its Fn layers
stay as they are), then reads everything back to check it took. restore() writes the original back.
"""
from __future__ import annotations

import time
from pathlib import Path
from typing import Callable, Optional

from . import store
from .pads import PadModel
from .via import ViaError, ViaPad, find, load_backup, save_backup

FN_CHOICES = ("keep", "tap", "all")  # (A: Fn stays Fn; B: tap for KeyDial, hold for Fn; C: KeyDial only)
BASE2_CHOICES = ("numpad", "keydial")  # (the pad's second base layer, Fn + 9: a plain number pad, or KeyDial's too)


class PadSetupError(RuntimeError):
    pass


def backups_dir() -> Path:
    return store.DATA_DIR / "pads"


def original_backup(model: PadModel) -> Path:
    return backups_dir() / f"{model.id.upper()}-original.json"


def connected(model: PadModel) -> bool:
    return find(model.vendor_id, model.product_id) is not None


def open_pad(model: PadModel, opener: Callable = ViaPad) -> ViaPad:
    path = find(model.vendor_id, model.product_id)
    if path is None:
        raise PadSetupError(f"The {model.name} isn't plugged in by USB (VIA only works over the cable).")
    return opener(path, model.matrix)


def keydial_layers(model: PadModel, base2: str = "keydial") -> tuple[int, ...]:
    """The pad's layers that get KeyDial's codes: both base layers, or just the first (base2 "numpad")."""
    return model.keydial_layers[:1] if base2 == "numpad" else model.keydial_layers


def planned_keymap(model: PadModel, fn: str, base2: str = "keydial") -> dict[tuple[int, int, int], int]:
    """(layer, row, col) -> the code KeyDial writes there."""
    return {(layer, key.row, key.col): model.keycode_for(key.id, layer, fn)
            for layer in keydial_layers(model, base2) for key in model.keys}


def layer_from_backup(saved: dict, layer: int) -> tuple[dict[tuple[int, int], int], tuple[int, int]]:
    """A layer's keys ((row, col) -> code) and its first knob (right, left) as a backup has them."""
    rows, cols = saved["rows"], saved["cols"]
    data = bytes.fromhex(saved["keymap"])
    start = layer * rows * cols * 2
    keys = {(r, c): int.from_bytes(data[start + (r * cols + c) * 2:start + (r * cols + c) * 2 + 2], "big")
            for r in range(rows) for c in range(cols)}
    right, left = saved["encoders"][layer][0]
    return keys, (right, left)


def set_up(model: PadModel, fn: str = "tap", pad: Optional[ViaPad] = None,
           progress: Callable[[str], None] = lambda message: None, base2: str = "numpad") -> dict:
    """Back the pad up, give its keys KeyDial's codes, check them. Returns what's saved in settings.
    base2 "numpad": the second base layer gets the pad's own number pad keys back (from the original
    backup), so Fn + 9 flips the pad between KeyDial and a plain number pad."""
    if fn not in FN_CHOICES or base2 not in BASE2_CHOICES:
        raise ValueError((fn, base2))
    own = pad is None
    pad = pad or open_pad(model)
    try:
        progress("Backing up its keys")
        saved = pad.backup()
        stamp = time.strftime("%Y%m%d-%H%M%S")
        dated = backups_dir() / f"{model.id.upper()}-backup-{stamp}.json"
        save_backup(saved, dated)
        original = original_backup(model)
        if not original.exists():  # (the pad as it came: kept for good)
            save_backup(saved, original)
        progress("Giving each key a KeyDial code")
        plan = planned_keymap(model, fn, base2)
        knobs = {layer: model.knob_codes for layer in keydial_layers(model, base2)}
        if base2 == "numpad":  # (the second base layer: the pad's own keys, as it came)
            stock = load_backup(original)
            for layer in model.keydial_layers[1:]:
                keys, knob = layer_from_backup(stock, layer)
                plan.update({(layer, row, col): code for (row, col), code in keys.items()
                             if any((k.row, k.col) == (row, col) for k in model.keys)})
                knobs[layer] = knob
        for (layer, row, col), code in plan.items():
            if pad.keycode(layer, row, col) != code:
                pad.set_keycode(layer, row, col, code)
        for layer, (right, left) in knobs.items():
            pad.set_encoder(layer, 0, True, right)
            pad.set_encoder(layer, 0, False, left)
        progress("Checking")
        wrong = [where for where, code in plan.items() if pad.keycode(*where) != code]
        wrong += [layer for layer, knob in knobs.items() if (pad.encoder(layer, 0, True), pad.encoder(layer, 0, False)) != knob]
        if wrong:
            raise PadSetupError(f"The pad didn't keep {len(wrong)} of KeyDial's codes: try again, or give it its "
                                "normal keys back.")
    except ViaError as exc:
        raise PadSetupError(f"The {model.name} stopped answering: {exc}") from None
    finally:
        if own:
            pad.close()
    return {"fn": fn, "base2": base2, "set_up": time.strftime("%Y-%m-%d %H:%M"), "backup": str(dated),
            "original": str(original)}


def restore(model: PadModel, pad: Optional[ViaPad] = None, backup: Optional[Path] = None) -> None:
    """Write the pad's own keys back (its original backup), and check them."""
    backup = backup or original_backup(model)
    if not backup.exists():
        raise PadSetupError(f"There's no backup of the {model.name}'s keys ({backup.name}).")
    saved = load_backup(backup)
    own = pad is None
    pad = pad or open_pad(model)
    try:
        pad.restore(saved)
        check = pad.backup()
        if check["keymap"] != saved["keymap"] or check["encoders"] != saved["encoders"]:
            raise PadSetupError("The pad's keys don't match the backup after writing it: try again.")
    except ViaError as exc:
        raise PadSetupError(f"The {model.name} stopped answering: {exc}") from None
    finally:
        if own:
            pad.close()


def is_set_up(model: PadModel, pad: ViaPad, fn: str, base2: str = "keydial") -> bool:
    """True if the pad still has KeyDial's codes (a firmware update or VIA could have changed them)."""
    plan = planned_keymap(model, fn, base2)
    return all(pad.keycode(*where) == code for where, code in list(plan.items())[:6])
