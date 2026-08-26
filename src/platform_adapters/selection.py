from __future__ import annotations

import time
import uuid
from collections.abc import Callable
from typing import Protocol

from pynput import keyboard

from src.platform_adapters.clipboard import Clipboard


class CopyCommand(Protocol):
    def copy_selection(self) -> None: ...


class PynputCopyCommand:
    def __init__(
        self,
        controller: keyboard.Controller | None = None,
        *,
        trust_checker: Callable[[], bool] | None = None,
    ) -> None:
        self._controller = controller or keyboard.Controller()
        self._trust_checker = trust_checker or _is_accessibility_trusted

    def copy_selection(self) -> None:
        _require_accessibility(self._trust_checker)
        with self._controller.pressed(keyboard.Key.cmd):
            self._controller.press("c")
            self._controller.release("c")


class PynputPasteCommand:
    def __init__(
        self,
        controller: keyboard.Controller | None = None,
        *,
        trust_checker: Callable[[], bool] | None = None,
    ) -> None:
        self._controller = controller or keyboard.Controller()
        self._trust_checker = trust_checker or _is_accessibility_trusted

    def paste_text(self) -> None:
        _require_accessibility(self._trust_checker)
        with self._controller.pressed(keyboard.Key.cmd):
            self._controller.press("v")
            self._controller.release("v")


class SelectionReader:
    def __init__(
        self,
        clipboard: Clipboard,
        copy_command: CopyCommand,
        *,
        pre_copy_delay_seconds: float = 0.12,
        settle_seconds: float = 0.08,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self._clipboard = clipboard
        self._copy_command = copy_command
        self._pre_copy_delay_seconds = pre_copy_delay_seconds
        self._settle_seconds = settle_seconds
        self._sleep = sleep

    def read_selected_text(self) -> str:
        sentinel = f"thoughtthread-no-selection-{uuid.uuid4()}"
        with self._clipboard.preserve():
            self._clipboard.set_text(sentinel)
            self._sleep(self._pre_copy_delay_seconds)
            self._copy_command.copy_selection()
            self._sleep(self._settle_seconds)
            value = self._clipboard.get_text()
            if value is None or value == sentinel:
                return ""
            return value.strip()


def _require_accessibility(trust_checker: Callable[[], bool]) -> None:
    if not trust_checker():
        raise PermissionError("Accessibility permission is required for keyboard automation.")


def _is_accessibility_trusted() -> bool:
    try:
        from ApplicationServices import AXIsProcessTrusted
    except ImportError as exc:  # pragma: no cover - macOS runtime dependency
        raise RuntimeError("macOS accessibility support is unavailable") from exc
    return bool(AXIsProcessTrusted())
