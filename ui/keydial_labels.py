"""What each key of a pad shows (its name, what it does, and whether it's inherited), for the editor's
picture and the Show Layout overlay alike."""

from __future__ import annotations

from typing import Optional

from core.keydial import document
from core.keydial.actions import describe
from core.keydial.pads import KD100, PADS, buttons_for
from core.keydial.protocol import DIAL_BUTTON


def key_labels(doc: dict, profile: str, pad: str, layer: int = 1, fn_choice: Optional[str] = None
               ) -> dict[str, tuple[str, str, bool]]:
    """button -> (name, what it does, inherited: from Default, or on layers 2-4 from layer 1).
    fn_choice: how the pad's Fn key was set up ("keep": it's the pad's own, not KeyDial's)."""
    resolved = document.resolve(doc, profile, pad, layer)
    inherits = resolved["parent"] is not None
    fn_key = PADS[pad].fn_key if pad != KD100 else None
    labels = {}
    for button, spec in resolved["buttons"].items():
        name = resolved["labels"].get(button, "")
        does = describe(spec)
        sub = does if name and name.lower() != does.lower() else ""  # (not "Mute" twice)
        if button == fn_key:  # (the Fn key: its tap is KeyDial's, held it's the pad's Fn)
            if fn_choice == "keep":
                name, sub = "Fn", "the pad's own"
            else:
                name, sub = name or "Fn", (f"tap: {does}" if does != "Nothing" else "held: Fn")
        labels[button] = (name or does, sub, inherits and button not in resolved["own"])
    for button in buttons_for(pad):  # (keys the profile leaves unset do nothing)
        if button != DIAL_BUTTON:
            labels.setdefault(button, ("", "Nothing", False))
    return labels
