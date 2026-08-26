from __future__ import annotations

import logging
import queue
import threading
from collections.abc import Callable

from pynput import keyboard


_SPECIAL_KEY_ALIASES = {
    "ctrl": "ctrl",
    "control": "ctrl",
    "shift": "shift",
    "alt": "alt",
    "option": "alt",
    "cmd": "cmd",
    "command": "cmd",
    "super": "cmd",
    "space": "space",
    "enter": "enter",
    "return": "enter",
    "esc": "esc",
    "escape": "esc",
}

_PYNPUT_SPECIAL_TOKEN_MAP = {
    keyboard.Key.ctrl: "ctrl",
    keyboard.Key.ctrl_l: "ctrl",
    keyboard.Key.ctrl_r: "ctrl",
    keyboard.Key.shift: "shift",
    keyboard.Key.shift_l: "shift",
    keyboard.Key.shift_r: "shift",
    keyboard.Key.alt: "alt",
    keyboard.Key.alt_l: "alt",
    keyboard.Key.alt_r: "alt",
    keyboard.Key.alt_gr: "alt",
    keyboard.Key.cmd: "cmd",
    keyboard.Key.cmd_l: "cmd",
    keyboard.Key.cmd_r: "cmd",
    keyboard.Key.space: "space",
    keyboard.Key.enter: "enter",
    keyboard.Key.esc: "esc",
}


def parse_hotkey(hotkey: str) -> set[str]:
    tokens = {_normalize_hotkey_token(part) for part in hotkey.split("+") if part.strip()}
    if not tokens:
        raise ValueError("Hotkey cannot be empty.")
    return tokens


def _normalize_hotkey_token(token: str) -> str:
    normalized = token.strip().lower().replace("<", "").replace(">", "")
    return _SPECIAL_KEY_ALIASES.get(normalized, normalized)


def _key_to_token(key: keyboard.Key | keyboard.KeyCode) -> str | None:
    if key in _PYNPUT_SPECIAL_TOKEN_MAP:
        return _PYNPUT_SPECIAL_TOKEN_MAP[key]
    if isinstance(key, keyboard.KeyCode) and key.char:
        return key.char.lower()
    return None


class PushToTalkHotkeyListener:
    def __init__(
        self,
        hotkey: str,
        on_hold_start: Callable[[], None],
        on_hold_end: Callable[[], None],
        logger: logging.Logger | None = None,
    ) -> None:
        self.required_tokens = parse_hotkey(hotkey)
        self.on_hold_start = on_hold_start
        self.on_hold_end = on_hold_end
        self.logger = logger or logging.getLogger(__name__)
        self.listener: keyboard.Listener | None = None
        self._pressed_tokens: set[str] = set()
        self._is_active = False
        self._lock = threading.Lock()
        self._callback_queue: queue.Queue[tuple[Callable[[], None], str] | None] = queue.Queue()
        self._callback_worker: threading.Thread | None = None

    def start(self) -> None:
        if self.listener is not None:
            return
        self.listener = keyboard.Listener(
            on_press=self._on_press,
            on_release=self._on_release,
        )
        self.listener.start()

    def stop(self) -> None:
        if self.listener is not None:
            listener = self.listener
            listener.stop()
            try:
                listener.join(timeout=5)
            except TypeError:  # pragma: no cover - simple injected test doubles
                listener.join()
            self.listener = None
        with self._lock:
            worker = self._callback_worker
            if worker is not None:
                self._callback_queue.put(None)
        if worker is not None and worker is not threading.current_thread():
            worker.join(timeout=5)
            if worker.is_alive():
                self.logger.warning("Push-to-talk callback cleanup is still finishing.")
            else:
                with self._lock:
                    self._callback_worker = None

    def join(self) -> None:
        if self.listener is not None:
            self.listener.join()

    def _on_press(self, key: keyboard.Key | keyboard.KeyCode) -> None:
        token = _key_to_token(key)
        if token is None:
            return
        with self._lock:
            self._pressed_tokens.add(token)
            if not self._is_active and self.required_tokens.issubset(self._pressed_tokens):
                self._is_active = True
                self._dispatch_callback(self.on_hold_start, "hold start")

    def _on_release(self, key: keyboard.Key | keyboard.KeyCode) -> None:
        token = _key_to_token(key)
        if token is None:
            return
        with self._lock:
            self._pressed_tokens.discard(token)
            if self._is_active and not self.required_tokens.issubset(self._pressed_tokens):
                self._is_active = False
                self._dispatch_callback(self.on_hold_end, "hold end")

    def _dispatch_callback(
        self,
        callback: Callable[[], None],
        transition: str,
    ) -> None:
        if self._callback_worker is None or not self._callback_worker.is_alive():
            self._callback_worker = threading.Thread(
                target=self._run_callbacks,
                daemon=True,
            )
            self._callback_worker.start()
        self._callback_queue.put((callback, transition))

    def _run_callbacks(self) -> None:
        while True:
            item = self._callback_queue.get()
            if item is None:
                return
            callback, transition = item
            self._invoke_callback(callback, transition)

    def _invoke_callback(
        self,
        callback: Callable[[], None],
        transition: str,
    ) -> None:
        try:
            callback()
        except Exception as exc:  # noqa: BLE001 - callback failure must not stop the listener
            self.logger.error(
                "Push-to-talk %s callback failed (%s).",
                transition,
                type(exc).__name__,
            )
