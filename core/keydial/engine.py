"""Engine: device events -> profile lookup -> actions.

Events arrive on the reader thread and are queued; a single worker thread
runs the actions in order, so a slow macro never blocks reading the device
and press/release ordering is always preserved.

The app (ui.keydial_app) also sets:
    paused       True: presses do nothing (the tray's Pause)
    pinned       manual mode's profile, used whatever app is in front; None: auto mode (the profile
                 follows the app in front)
    own_window   returns True while KeyDial's own window is in front: presses then pick keys in
                 the editor instead of sending shortcuts into it
    on_state     called (profile, dial mode name or None, mode index, mode count, why) when the
                 profile in use or its dial mode changes; why is "profile" or "dial"
    on_pin       called (profile or None) when a Profile action switches mode or profile
    on_overlay   called (show, pad) when a Show Layout action shows or hides a pad's layout ("both": both)
"""
from __future__ import annotations

import logging
import queue
import threading
import time
from typing import Callable, Optional, Protocol

from .actions import Action, Delay, DialMode, Hold, Keys, Launch, Layer, Macro, ProfileSwitch, Scroll, ShowLayout, Text
from .foreground import get_foreground_exe
from .keys import MODIFIERS
from .profiles import Config, Profile
from .protocol import ButtonEvent, DialEvent, Event

log = logging.getLogger(__name__)


class Output(Protocol):
    def press_combo(self, combo: tuple[str, ...]) -> None: ...
    def release_combo(self, combo: tuple[str, ...]) -> None: ...
    def tap_combo(self, combo: tuple[str, ...]) -> None: ...
    def type_text(self, text: str) -> None: ...
    def scroll(self, dx: int, dy: int, modifiers: tuple[str, ...] = ()) -> None: ...
    def launch(self, target: str, args: tuple[str, ...] = ()) -> None: ...


class Engine:
    def __init__(
        self,
        get_config: Callable[[], Config],
        output: Output,
        foreground: Callable[[], Optional[str]] = get_foreground_exe,
        notify: Callable[[str], None] = print,
        verbose: bool = False,
        sleep: Callable[[float], None] = time.sleep,
        own_window: Callable[[], bool] = lambda: False,
        on_state: Optional[Callable[[str, Optional[str], int, int, str], None]] = None,
        on_pin: Optional[Callable[[Optional[str]], None]] = None,
        on_overlay: Optional[Callable[[bool, str], None]] = None,
    ) -> None:
        self._get_config = get_config
        self._out = output
        self._foreground = foreground
        self._notify = notify
        self._verbose = verbose
        self._sleep = sleep
        self._own_window = own_window
        self._on_state = on_state
        self._on_pin = on_pin
        self._on_overlay = on_overlay
        self._layers: dict[str, int] = {}  # (pad -> the layer on: 1 to 4)
        self._layer_before: dict[tuple[str, str], int] = {}  # ((pad, button) holding a layer -> the layer before)
        self._overlay_shown: Optional[str] = None  # (the pad a Show Layout toggled on, or None)
        self._event: tuple[str, str] = ("kd100", "")  # (the pad and button of the press being run)
        self.paused = False
        self.pinned: Optional[str] = None
        # button -> action that ran on press (so release matches it even if focus changed)
        self._pressed: dict[tuple[str, str], Optional[Action]] = {}  # ((pad, button) -> its action)
        self._dial_mode: dict[str, int] = {}  # profile name (and pad) -> mode index
        self.pad = "kd100"  # (the pad the last event came from: whose layout and dial modes are used)
        self._last_profile: Optional[str] = None
        self._queue: "queue.Queue[Optional[Event]]" = queue.Queue()
        self._thread: Optional[threading.Thread] = None

    # -- threading ---------------------------------------------------------
    def start(self) -> None:
        self._thread = threading.Thread(target=self._worker, name="KeyDialEngine", daemon=True)
        self._thread.start()

    def stop(self, timeout: float = 2.0) -> None:
        self._queue.put(None)
        if self._thread:
            self._thread.join(timeout)
        self.release_all()

    def handle(self, event: Event) -> None:
        """Thread-safe entry point (pass this to KD100Reader)."""
        self._queue.put(event)

    def _worker(self) -> None:
        while True:
            ev = self._queue.get()
            if ev is None:
                return
            try:
                self.process(ev)
            except Exception:
                log.exception("failed to process %r", ev)
                self._notify(f"error while handling {ev}; see log")

    # -- state -------------------------------------------------------------
    def _dial(self, profile: Profile) -> list:
        return profile.layout(self.pad).dial

    def _mode_key(self, profile: Profile) -> str:
        return profile.name if self.pad == "kd100" else f"{profile.name}|{self.pad}"

    def _mode_index(self, profile: Profile) -> int:
        n = len(self._dial(profile))
        return self._dial_mode.get(self._mode_key(profile), 0) % n if n else 0

    def layer(self, pad: str = "kd100") -> int:
        """The layer a pad is on (1 to 4)."""
        return self._layers.get(pad, 1)

    def mode_index(self, profile_name: str, pad: str, count: int) -> int:
        """The dial mode a profile is on, for a pad (the editor shows it)."""
        key = profile_name if pad == "kd100" else f"{profile_name}|{pad}"
        return self._dial_mode.get(key, 0) % count if count else 0

    def dial_mode_name(self, profile: Profile) -> Optional[str]:
        dial = self._dial(profile)
        return dial[self._mode_index(profile)].name if dial else None

    def release_all(self) -> None:
        """Release any keys still held by 'hold' actions (safety on stop/disconnect)."""
        for btn, action in list(self._pressed.items()):
            if isinstance(action, Hold):
                self._out.release_combo(action.combo)
        self._pressed.clear()

    # -- processing (synchronous; called by the worker, or directly in tests)
    def _current_profile(self) -> tuple[Profile, Optional[str]]:
        exe = self._foreground()
        config = self._get_config()
        prof = config.named(self.pinned) or config.profile_for(exe)
        if prof.name != self._last_profile:
            if self._last_profile is not None and not self._layer_before:
                self._layers.clear()  # (another profile: its layer 1, unless a layer key is held)
            self._last_profile = prof.name
            mode = self.dial_mode_name(prof)
            self._notify(f"profile: {prof.name}" + (f"  (dial: {mode})" if mode else ""))
            self._tell(prof, "profile")
        return prof, exe

    def _tell(self, prof: Profile, why: str) -> None:
        if self._on_state is None:
            return
        n = len(self._dial(prof))
        index = self._mode_index(prof)
        layer = self.layer(self.pad)
        name = prof.name + (f" \u00b7 Layer {layer}" if layer > 1 else "")
        try:
            self._on_state(name, self.dial_mode_name(prof), index, n, why)
        except Exception:  # (never let the pop-up stop the keys)
            log.exception("on_state failed")

    def current(self) -> tuple[str, Optional[str], int, int]:
        """(profile, dial mode, mode index, mode count) for the app in front now."""
        config = self._get_config()
        prof = config.named(self.pinned) or config.profile_for(self._foreground())
        return prof.name, self.dial_mode_name(prof), self._mode_index(prof), len(self._dial(prof))

    def process(self, ev: Event) -> None:
        if isinstance(ev, ButtonEvent) and not ev.pressed and (ev.pad, ev.button) in self._pressed:
            pass  # (a release always ends what its press started, even if paused since)
        elif self.paused or self._own_window():
            return
        if ev.pad != self.pad:
            self.pad = ev.pad
            self._last_profile = None  # (the pop-up shows the other pad's dial modes)
        if isinstance(ev, ButtonEvent):
            if ev.pressed:
                prof, exe = self._current_profile()
                action = prof.layout(ev.pad).action(ev.button, self.layer(ev.pad))
                if isinstance(action, Keys) and all(key in MODIFIERS for key in action.combo):
                    # A shortcut that's only Ctrl / Shift / Alt / Win is held for as long as the key is,
                    # so it combines with the next KD100 key (a tap of Ctrl alone does nothing anyway)
                    action = Hold(action.combo)
                self._pressed[(ev.pad, ev.button)] = action
                if self._verbose:
                    self._notify(f"{ev.button} down  [{exe or '?'} -> {prof.name}]  {action}")
                self._event = (ev.pad, ev.button)
                self._run(action, prof, press=True)
            else:
                action = self._pressed.pop((ev.pad, ev.button), None)
                if isinstance(action, Hold):
                    self._out.release_combo(action.combo)
                elif isinstance(action, Layer) and (ev.pad, ev.button) in self._layer_before:
                    before = self._layer_before.pop((ev.pad, ev.button))
                    if self.layer(ev.pad) == action.layer:  # (held: back to the layer before)
                        self._set_layer(ev.pad, before)
                elif isinstance(action, ShowLayout) and action.mode == "hold":
                    self._overlay(False, self._overlay_pad(action, ev.pad))
        elif isinstance(ev, DialEvent):
            prof, exe = self._current_profile()
            dial = self._dial(prof)
            if not dial:
                return
            mode = dial[self._mode_index(prof)]
            action = mode.cw if ev.step > 0 else mode.ccw
            if self._verbose:
                d = "cw" if ev.step > 0 else "ccw"
                self._notify(f"dial {d}  [{exe or '?'} -> {prof.name} / {mode.name}]  {action}")
            self._run(action, prof, press=True)

    def _run(self, action: Optional[Action], prof: Profile, press: bool) -> None:
        if action is None:
            return
        if isinstance(action, Hold):
            self._out.press_combo(action.combo)
        elif isinstance(action, Keys):
            self._out.tap_combo(action.combo)
        elif isinstance(action, Text):
            self._out.type_text(action.text)
        elif isinstance(action, Scroll):
            self._out.scroll(action.dx, action.dy, action.modifiers)
        elif isinstance(action, Launch):
            try:
                self._out.launch(action.target, action.args)
            except OSError as exc:
                self._notify(f"couldn't launch {action.target!r}: {exc}")
        elif isinstance(action, Delay):
            self._sleep(action.ms / 1000)
        elif isinstance(action, Macro):
            for step in action.steps:
                self._run(step, prof, press=True)
        elif isinstance(action, DialMode):
            self._switch_dial_mode(prof, action.target)
        elif isinstance(action, ProfileSwitch):
            self._switch_profile(prof, action.target)
        elif isinstance(action, Layer):
            pad, button = self._event
            current = self.layer(pad)
            if action.mode == "hold":
                self._layer_before[(pad, button)] = current
                self._set_layer(pad, action.layer)
            elif action.mode == "toggle":
                self._set_layer(pad, 1 if current == action.layer else action.layer)
            else:
                self._set_layer(pad, action.layer)
        elif isinstance(action, ShowLayout):
            shown = self._overlay_pad(action, self._event[0])
            if action.mode == "toggle" and self._overlay_shown == shown:
                self._overlay(False, shown)
            else:
                self._overlay(True, shown)

    def _set_layer(self, pad: str, layer: int) -> None:
        if self._layers.get(pad, 1) == layer:
            return
        self._layers[pad] = layer
        self._notify(f"{pad}: layer {layer}")
        self.pad = pad
        config = self._get_config()
        self._tell(config.named(self.pinned) or config.profile_for(self._foreground()), "layer")

    @staticmethod
    def _overlay_pad(action: ShowLayout, pad: str) -> str:
        return pad if action.pad == "this" else action.pad

    def _overlay(self, show: bool, pad: str) -> None:
        self._overlay_shown = pad if show else None
        if self._on_overlay is not None:
            try:
                self._on_overlay(show, pad)
            except Exception:
                log.exception("on_overlay failed")

    def _switch_profile(self, prof: Profile, target: str) -> None:
        """Manual mode with the next / previous / named profile, or ("auto") back to auto mode."""
        config = self._get_config()
        names = [p.name for p in config.profiles]
        if target == "auto":
            pinned = None
        elif target in ("next", "prev"):
            index = names.index(prof.name) if prof.name in names else 0
            pinned = names[(index + (1 if target == "next" else -1)) % len(names)]
        elif config.named(target) is not None:
            pinned = target
        else:
            self._notify(f"no profile called {target!r}")
            return
        self.pinned = pinned
        if self._on_pin is not None:
            try:
                self._on_pin(pinned)
            except Exception:
                log.exception("on_pin failed")
        self._last_profile = None  # (so the pop-up says which profile is in use now)
        self._current_profile()

    def _switch_dial_mode(self, prof: Profile, target: str) -> None:
        dial = self._dial(prof)
        if not dial:
            return
        n = len(dial)
        cur = self._mode_index(prof)
        if target == "next":
            new = (cur + 1) % n
        elif target == "prev":
            new = (cur - 1) % n
        else:
            names = [m.name.lower() for m in dial]
            if target.lower() not in names:
                self._notify(f"{prof.name}: no dial mode called {target!r}")
                return
            new = names.index(target.lower())
        self._dial_mode[self._mode_key(prof)] = new
        self._notify(f"{prof.name}: dial -> {dial[new].name}")
        self._tell(prof, "dial")
