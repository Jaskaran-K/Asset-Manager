"""Reading a pad that's a keyboard (the EPOMAKER EK21), once KeyDial has set it up.

Its keys send codes no other keyboard sends (core.keydial.pads), so a system-wide keyboard hook can
take them: they're swallowed (no app ever sees them) and become the same press / release / dial
events the KD100's reader gives. Every other key, from any keyboard, passes as normal.

The pad reports every key held (NKRO), so chords are real. Windows repeats a held key's press; only
the first counts. Keys KeyDial itself sends (injected) are never taken.
"""
from __future__ import annotations

import logging
import threading
from typing import Callable, Optional

from .pads import PadModel
from .protocol import ButtonEvent, DialEvent, Event

log = logging.getLogger(__name__)

WM_KEYDOWN, WM_KEYUP, WM_SYSKEYDOWN, WM_SYSKEYUP = 0x100, 0x101, 0x104, 0x105
LLKHF_EXTENDED, LLKHF_INJECTED = 0x01, 0x10


class PadHookReader:
    """on_event(event) is called on the hook's thread: keep it quick (Engine.handle only queues)."""

    def __init__(self, model: PadModel, on_event: Callable[[Event], None],
                 on_status: Optional[Callable[[str], None]] = None) -> None:
        self.model = model
        self._on_event = on_event
        self._on_status = on_status or (lambda status: None)
        self._table = model.scan_to_button()
        self._held: set[str] = set()
        self._lock = threading.Lock()
        self._listener = None

    def start(self) -> None:
        if self._listener is not None:
            return
        from pynput import keyboard

        self._listener = keyboard.Listener(win32_event_filter=self._filter)
        self._listener.start()
        self._on_status("listening")

    def stop(self, timeout: float = 2.0) -> None:
        listener, self._listener = self._listener, None
        if listener is not None:
            listener.stop()
        with self._lock:
            held, self._held = self._held, set()
        for button in held:  # (let go of anything still held)
            self._emit(ButtonEvent(button, False, self.model.id))

    # -- the hook (runs on pynput's hook thread for every key from every keyboard) -------------------
    def _filter(self, msg: int, data) -> bool:
        if self.take(msg, data.scanCode, data.flags):
            listener = self._listener
            if listener is not None:
                listener.suppress_event()  # (raises: the key goes no further)
        return True

    def take(self, msg: int, scan: int, flags: int) -> bool:
        """Turn one key into pad events; True if it's the pad's (then it's swallowed)."""
        if flags & LLKHF_INJECTED:
            return False
        target = self._table.get((scan, bool(flags & LLKHF_EXTENDED)))
        if target is None:
            return False
        down = msg in (WM_KEYDOWN, WM_SYSKEYDOWN)
        if target in ("+1", "-1"):
            if down:
                self._emit(DialEvent(1 if target == "+1" else -1, self.model.id))
            return True
        with self._lock:
            if down:
                if target in self._held:
                    return True  # (Windows' key repeat)
                self._held.add(target)
            elif target in self._held:
                self._held.discard(target)
            else:
                return True
        self._emit(ButtonEvent(target, down, self.model.id))
        return True

    def _emit(self, event: Event) -> None:
        try:
            self._on_event(event)
        except Exception:  # (never let a handler break the hook: every key on the PC goes through it)
            log.exception("pad event handler failed for %r", event)
