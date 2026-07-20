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
    def __init__(self, controller: keyboard.Controller | None = None) -> None:
        self._controller = controller or keyboard.Controller()

    def copy_selection(self) -> None:
        with self._controller.pressed(keyboard.Key.cmd):
            self._controller.press("c")
            self._controller.release("c")


class PynputPasteCommand:
    def __init__(self, controller: keyboard.Controller | None = None) -> None:
        self._controller = controller or keyboard.Controller()

    def paste_text(self) -> None:
        with self._controller.pressed(keyboard.Key.cmd):
            self._controller.press("v")
            self._controller.release("v")


class SelectionReader:
    def __init__(
        self,
        clipboard: Clipboard,
        copy_command: CopyCommand,
        *,
        settle_seconds: float = 0.08,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self._clipboard = clipboard
        self._copy_command = copy_command
        self._settle_seconds = settle_seconds
        self._sleep = sleep

    def read_selected_text(self) -> str:
        sentinel = f"thoughtthread-no-selection-{uuid.uuid4()}"
        with self._clipboard.preserve():
            self._clipboard.set_text(sentinel)
            self._copy_command.copy_selection()
            self._sleep(self._settle_seconds)
            value = self._clipboard.get_text()
            if value is None or value == sentinel:
                return ""
            return value.strip()
