from __future__ import annotations

import threading
from collections.abc import Callable, Mapping

from pynput import keyboard


class GlobalHotkeyListener:
    def __init__(
        self,
        bindings: Mapping[str, Callable[[], None]],
        *,
        error_handler: Callable[[str, Exception], None] | None = None,
        listener_factory: Callable[[dict[str, Callable[[], None]]], object] | None = None,
    ) -> None:
        if not bindings:
            raise ValueError("At least one hotkey binding is required")
        self._bindings = dict(bindings)
        self._error_handler = error_handler or self._print_error
        self._listener_factory = listener_factory or keyboard.GlobalHotKeys
        self._listener: object | None = None
        self._callback_condition = threading.Condition()
        self._active_callbacks = 0

    def start(self) -> None:
        if self._listener is not None:
            return
        wrapped = {
            hotkey: self._safe_callback(hotkey, callback)
            for hotkey, callback in self._bindings.items()
        }
        self._listener = self._listener_factory(wrapped)
        self._listener.start()

    def join(self) -> None:
        if self._listener is not None:
            self._listener.join()

    def stop(self) -> None:
        if self._listener is not None:
            listener = self._listener
            listener.stop()
            try:
                listener.join(timeout=5)
            except TypeError:  # pragma: no cover - simple injected test doubles
                listener.join()
            self._listener = None
        with self._callback_condition:
            completed = self._callback_condition.wait_for(
                lambda: self._active_callbacks == 0,
                timeout=5,
            )
        if not completed:
            print("A hotkey callback is still finishing during shutdown.")

    def _safe_callback(
        self,
        hotkey: str,
        callback: Callable[[], None],
    ) -> Callable[[], None]:
        def invoke() -> None:
            with self._callback_condition:
                self._active_callbacks += 1
            try:
                callback()
            except Exception as exc:  # noqa: BLE001 - boundary must stay alive
                self._error_handler(hotkey, exc)
            finally:
                with self._callback_condition:
                    self._active_callbacks -= 1
                    self._callback_condition.notify_all()

        return invoke

    @staticmethod
    def _print_error(hotkey: str, error: Exception) -> None:
        print(f"Hotkey action failed for {hotkey} ({type(error).__name__}).")
