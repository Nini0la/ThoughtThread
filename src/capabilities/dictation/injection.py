from __future__ import annotations

import time
from collections.abc import Callable
from contextlib import AbstractContextManager, nullcontext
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
        post_paste_settle_seconds: float = 0.05,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self._clipboard = clipboard
        self._paste_command = paste_command
        self._settle_seconds = settle_seconds
        self._post_paste_settle_seconds = post_paste_settle_seconds
        self._sleep = sleep

    def inject_text(
        self,
        text: str,
        *,
        paste_guard: Callable[[], AbstractContextManager[None]] | None = None,
    ) -> bool:
        if not text.strip():
            return False
        with self._clipboard.preserve():
            self._clipboard.set_text(text)
            self._sleep(self._settle_seconds)
            guard = paste_guard() if paste_guard is not None else nullcontext()
            with guard:
                self._paste_command.paste_text()
            self._sleep(self._post_paste_settle_seconds)
        return True
