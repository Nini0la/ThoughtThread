from __future__ import annotations

from collections.abc import Iterator
from contextlib import AbstractContextManager, contextmanager
from dataclasses import dataclass
from threading import RLock, local
from typing import Any, Protocol


_PASTEBOARD_TRANSACTION_LOCK = RLock()
_PASTEBOARD_TRANSACTION_STATE = local()


@dataclass(frozen=True)
class PasteboardSnapshot:
    items: tuple[dict[str, Any], ...]


class Clipboard(Protocol):
    def snapshot(self) -> object: ...

    def restore(self, snapshot: object) -> None: ...

    def get_text(self) -> str | None: ...

    def set_text(self, value: str) -> None: ...

    def preserve(self) -> AbstractContextManager[None]: ...


class MacPasteboard:
    """Preserve all pasteboard item types while temporarily using selected text."""

    def __init__(self, pasteboard: Any | None = None) -> None:
        if pasteboard is None:
            try:
                from AppKit import NSPasteboard
            except ImportError as exc:  # pragma: no cover - depends on macOS runtime
                raise RuntimeError("macOS pasteboard support is unavailable") from exc
            pasteboard = NSPasteboard.generalPasteboard()
        self._pasteboard = pasteboard

    def snapshot(self) -> PasteboardSnapshot:
        items: list[dict[str, Any]] = []
        for item in self._pasteboard.pasteboardItems() or []:
            values: dict[str, Any] = {}
            for pasteboard_type in item.types() or []:
                data = item.dataForType_(pasteboard_type)
                if data is not None:
                    values[str(pasteboard_type)] = data
            items.append(values)
        return PasteboardSnapshot(tuple(items))

    def restore(self, snapshot: object) -> None:
        if not isinstance(snapshot, PasteboardSnapshot):
            raise TypeError("Expected a PasteboardSnapshot")
        try:
            from AppKit import NSPasteboardItem
        except ImportError as exc:  # pragma: no cover - depends on macOS runtime
            raise RuntimeError("macOS pasteboard support is unavailable") from exc

        self._pasteboard.clearContents()
        restored_items = []
        for values in snapshot.items:
            item = NSPasteboardItem.alloc().init()
            for pasteboard_type, data in values.items():
                if item.setData_forType_(data, pasteboard_type) is False:
                    raise RuntimeError("Could not restore a macOS pasteboard item")
            restored_items.append(item)
        if restored_items and self._pasteboard.writeObjects_(restored_items) is False:
            raise RuntimeError("Could not restore the macOS pasteboard")

    def get_text(self) -> str | None:
        try:
            from AppKit import NSPasteboardTypeString
        except ImportError as exc:  # pragma: no cover - depends on macOS runtime
            raise RuntimeError("macOS pasteboard support is unavailable") from exc
        value = self._pasteboard.stringForType_(NSPasteboardTypeString)
        self._mark_transaction_change()
        return str(value) if value is not None else None

    def set_text(self, value: str) -> None:
        try:
            from AppKit import NSPasteboardTypeString
        except ImportError as exc:  # pragma: no cover - depends on macOS runtime
            raise RuntimeError("macOS pasteboard support is unavailable") from exc
        self._pasteboard.clearContents()
        if not self._pasteboard.setString_forType_(value, NSPasteboardTypeString):
            raise RuntimeError("Could not write text to the macOS pasteboard")
        self._mark_transaction_change()

    @contextmanager
    def preserve(self) -> Iterator[None]:
        with _PASTEBOARD_TRANSACTION_LOCK:
            snapshot = self.snapshot()
            stack = getattr(_PASTEBOARD_TRANSACTION_STATE, "change_counts", None)
            if stack is None:
                stack = []
                _PASTEBOARD_TRANSACTION_STATE.change_counts = stack
            stack.append(self._change_count())
            try:
                yield
            finally:
                expected_change = stack[-1]
                current_change = self._change_count()
                if (
                    expected_change is None
                    or current_change is None
                    or current_change == expected_change
                ):
                    self.restore(snapshot)
                stack.pop()
                if stack:
                    stack[-1] = self._change_count()

    def _change_count(self) -> int | None:
        change_count = getattr(self._pasteboard, "changeCount", None)
        return int(change_count()) if change_count is not None else None

    def _mark_transaction_change(self) -> None:
        stack = getattr(_PASTEBOARD_TRANSACTION_STATE, "change_counts", None)
        if stack:
            stack[-1] = self._change_count()
