from __future__ import annotations

from contextlib import contextmanager
from types import SimpleNamespace

import pytest

from src.platform_adapters.active_application import MacActiveApplicationDetector
from src.platform_adapters.clipboard import MacPasteboard
from src.platform_adapters.hotkeys import GlobalHotkeyListener
from src.platform_adapters.selection import SelectionReader


class FakeClipboard:
    def __init__(self, value="original"):
        self.value = value
        self.restored = False

    def snapshot(self):
        return self.value

    def restore(self, snapshot):
        self.value = snapshot
        self.restored = True

    def get_text(self):
        return self.value

    def set_text(self, value):
        self.value = value

    @contextmanager
    def preserve(self):
        snapshot = self.snapshot()
        try:
            yield
        finally:
            self.restore(snapshot)


class FakeCopyCommand:
    def __init__(self, clipboard, selected_text=None, error=None):
        self.clipboard = clipboard
        self.selected_text = selected_text
        self.error = error

    def copy_selection(self):
        if self.error:
            raise self.error
        if self.selected_text is not None:
            self.clipboard.set_text(self.selected_text)


def test_selection_reader_returns_selection_and_restores_clipboard():
    clipboard = FakeClipboard()
    reader = SelectionReader(
        clipboard,
        FakeCopyCommand(clipboard, "  selected words  "),
        sleep=lambda _: None,
    )

    assert reader.read_selected_text() == "selected words"
    assert clipboard.value == "original"
    assert clipboard.restored is True


def test_selection_reader_reports_no_selection_without_returning_old_clipboard():
    clipboard = FakeClipboard("unrelated clipboard text")
    reader = SelectionReader(
        clipboard,
        FakeCopyCommand(clipboard),
        sleep=lambda _: None,
    )

    assert reader.read_selected_text() == ""
    assert clipboard.value == "unrelated clipboard text"


def test_selection_reader_restores_clipboard_when_copy_fails():
    clipboard = FakeClipboard()
    reader = SelectionReader(
        clipboard,
        FakeCopyCommand(clipboard, error=RuntimeError("permission denied")),
        sleep=lambda _: None,
    )

    with pytest.raises(RuntimeError, match="permission denied"):
        reader.read_selected_text()

    assert clipboard.value == "original"


class FakeListener:
    def __init__(self, bindings):
        self.bindings = bindings
        self.started = False
        self.stopped = False
        self.joined = False

    def start(self):
        self.started = True

    def stop(self):
        self.stopped = True

    def join(self):
        self.joined = True


def test_global_hotkeys_wrap_errors_and_keep_listener_controllable():
    listeners = []
    errors = []

    def factory(bindings):
        listener = FakeListener(bindings)
        listeners.append(listener)
        return listener

    listener = GlobalHotkeyListener(
        {"<ctrl>+r": lambda: (_ for _ in ()).throw(RuntimeError("boom"))},
        error_handler=lambda hotkey, error: errors.append((hotkey, str(error))),
        listener_factory=factory,
    )

    listener.start()
    listener.start()
    listeners[0].bindings["<ctrl>+r"]()
    listener.join()
    listener.stop()

    assert len(listeners) == 1
    assert listeners[0].started and listeners[0].joined and listeners[0].stopped
    assert errors == [("<ctrl>+r", "boom")]


def test_global_hotkeys_require_at_least_one_binding():
    with pytest.raises(ValueError, match="At least one"):
        GlobalHotkeyListener({})


class FakePasteboardItem:
    def __init__(self, values=None):
        self.values = dict(values or {})

    @classmethod
    def alloc(cls):
        return cls()

    def init(self):
        return self

    def types(self):
        return list(self.values)

    def dataForType_(self, pasteboard_type):
        return self.values.get(pasteboard_type)

    def setData_forType_(self, data, pasteboard_type):
        self.values[pasteboard_type] = data


class FakePasteboard:
    def __init__(self, items):
        self.items = list(items)

    def pasteboardItems(self):
        return self.items

    def clearContents(self):
        self.items = []

    def writeObjects_(self, items):
        self.items = list(items)

    def stringForType_(self, pasteboard_type):
        if not self.items:
            return None
        return self.items[0].values.get(pasteboard_type)

    def setString_forType_(self, value, pasteboard_type):
        self.items = [FakePasteboardItem({pasteboard_type: value})]
        return True


def test_mac_pasteboard_restores_rich_item_types(monkeypatch):
    appkit = SimpleNamespace(
        NSPasteboardItem=FakePasteboardItem,
        NSPasteboardTypeString="public.utf8-plain-text",
    )
    monkeypatch.setitem(__import__("sys").modules, "AppKit", appkit)
    original = FakePasteboardItem(
        {
            "public.utf8-plain-text": "original",
            "public.png": b"image-bytes",
        }
    )
    pasteboard = FakePasteboard([original])
    clipboard = MacPasteboard(pasteboard)

    with clipboard.preserve():
        clipboard.set_text("temporary")
        assert clipboard.get_text() == "temporary"

    assert pasteboard.items[0].values == original.values


def test_active_application_prefers_window_context(monkeypatch):
    monkeypatch.setattr(
        MacActiveApplicationDetector,
        "_appkit_name",
        staticmethod(lambda: "Safari"),
    )
    detector = MacActiveApplicationDetector(
        run=lambda *args, **kwargs: SimpleNamespace(
            stdout="Safari | ThoughtThread plan\n"
        )
    )

    assert detector.detect() == "Safari | ThoughtThread plan"


def test_active_application_falls_back_to_appkit(monkeypatch):
    monkeypatch.setattr(
        MacActiveApplicationDetector,
        "_appkit_name",
        staticmethod(lambda: "Notes"),
    )
    detector = MacActiveApplicationDetector(
        run=lambda *args, **kwargs: (_ for _ in ()).throw(
            RuntimeError("permission denied")
        )
    )

    assert detector.detect() == "Notes"
