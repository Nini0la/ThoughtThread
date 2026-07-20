from __future__ import annotations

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
            self._listener.stop()
            self._listener = None

    def _safe_callback(
        self,
        hotkey: str,
        callback: Callable[[], None],
    ) -> Callable[[], None]:
        def invoke() -> None:
            try:
                callback()
            except Exception as exc:  # noqa: BLE001 - boundary must stay alive
                self._error_handler(hotkey, exc)

        return invoke

    @staticmethod
    def _print_error(hotkey: str, error: Exception) -> None:
        print(f"Hotkey action failed for {hotkey}: {error}")
