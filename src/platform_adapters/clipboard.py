from __future__ import annotations

from collections.abc import Iterator
from contextlib import AbstractContextManager, contextmanager
from dataclasses import dataclass
from typing import Any, Protocol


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
                item.setData_forType_(data, pasteboard_type)
            restored_items.append(item)
        if restored_items:
            self._pasteboard.writeObjects_(restored_items)

    def get_text(self) -> str | None:
        try:
            from AppKit import NSPasteboardTypeString
        except ImportError as exc:  # pragma: no cover - depends on macOS runtime
            raise RuntimeError("macOS pasteboard support is unavailable") from exc
        value = self._pasteboard.stringForType_(NSPasteboardTypeString)
        return str(value) if value is not None else None

    def set_text(self, value: str) -> None:
        try:
            from AppKit import NSPasteboardTypeString
        except ImportError as exc:  # pragma: no cover - depends on macOS runtime
            raise RuntimeError("macOS pasteboard support is unavailable") from exc
        self._pasteboard.clearContents()
        if not self._pasteboard.setString_forType_(value, NSPasteboardTypeString):
            raise RuntimeError("Could not write text to the macOS pasteboard")

    @contextmanager
    def preserve(self) -> Iterator[None]:
        snapshot = self.snapshot()
        try:
            yield
        finally:
            self.restore(snapshot)
