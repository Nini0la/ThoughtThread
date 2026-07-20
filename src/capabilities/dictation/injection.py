from __future__ import annotations

import time
from collections.abc import Callable
from typing import Protocol

from src.platform_adapters.clipboard import Clipboard


class PasteCommand(Protocol):
    def paste_text(self) -> None: ...


class TextInjector:
    def __init__(
        self,
        clipboard: Clipboard,
        paste_command: PasteCommand,
        *,
        settle_seconds: float = 0.05,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self._clipboard = clipboard
        self._paste_command = paste_command
        self._settle_seconds = settle_seconds
        self._sleep = sleep

    def inject_text(self, text: str) -> bool:
        if not text.strip():
            return False
        with self._clipboard.preserve():
            self._clipboard.set_text(text)
            self._sleep(self._settle_seconds)
            self._paste_command.paste_text()
        return True
