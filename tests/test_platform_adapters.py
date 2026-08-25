from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from threading import Event
from types import SimpleNamespace

import pytest

from src.platform_adapters.active_application import MacActiveApplicationDetector
from src.platform_adapters.clipboard import MacPasteboard
from src.platform_adapters.hotkeys import GlobalHotkeyListener
from src.platform_adapters.selection import (
    PynputCopyCommand,
    PynputPasteCommand,
    SelectionReader,
)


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


class FakeKeyboardController:
    def __init__(self):
        self.keys = []

    @contextmanager
    def pressed(self, key):
        self.keys.append(("modifier", key))
        yield

    def press(self, key):
        self.keys.append(("press", key))

    def release(self, key):
        self.keys.append(("release", key))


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


@pytest.mark.parametrize(
    ("command_type", "method_name"),
    [
        (PynputCopyCommand, "copy_selection"),
        (PynputPasteCommand, "paste_text"),
    ],
)
def test_keyboard_automation_requires_accessibility_trust(command_type, method_name):
    controller = FakeKeyboardController()
    command = command_type(controller, trust_checker=lambda: False)

    with pytest.raises(PermissionError, match="Accessibility permission"):
        getattr(command, method_name)()

    assert controller.keys == []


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
        self.change_count = 0

    def pasteboardItems(self):
        return self.items

    def clearContents(self):
        self.items = []
        self.change_count += 1

    def writeObjects_(self, items):
        self.items = list(items)
        self.change_count += 1

    def stringForType_(self, pasteboard_type):
        if not self.items:
            return None
        return self.items[0].values.get(pasteboard_type)

    def setString_forType_(self, value, pasteboard_type):
        self.items = [FakePasteboardItem({pasteboard_type: value})]
        self.change_count += 1
        return True

    def changeCount(self):
        return self.change_count

    def external_set_text(self, value):
        self.items = [FakePasteboardItem({"public.utf8-plain-text": value})]
        self.change_count += 1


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


def test_mac_pasteboard_preserve_is_reentrant_and_exception_safe(monkeypatch):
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
    outer = MacPasteboard(pasteboard)
    inner = MacPasteboard(pasteboard)

    with pytest.raises(RuntimeError, match="boom"):
        with outer.preserve():
            outer.set_text("outer")
            with inner.preserve():
                inner.set_text("inner")
            assert outer.get_text() == "outer"
            raise RuntimeError("boom")

    assert pasteboard.items[0].values == original.values


def test_mac_pasteboard_does_not_overwrite_newer_external_clipboard(monkeypatch):
    appkit = SimpleNamespace(
        NSPasteboardItem=FakePasteboardItem,
        NSPasteboardTypeString="public.utf8-plain-text",
    )
    monkeypatch.setitem(__import__("sys").modules, "AppKit", appkit)
    pasteboard = FakePasteboard([FakePasteboardItem({"public.utf8-plain-text": "original"})])
    clipboard = MacPasteboard(pasteboard)

    with clipboard.preserve():
        clipboard.set_text("temporary")
        pasteboard.external_set_text("newer external value")

    assert clipboard.get_text() == "newer external value"


def test_mac_pasteboard_preserve_serializes_adapter_instances(monkeypatch):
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
    first = MacPasteboard(pasteboard)
    second = MacPasteboard(pasteboard)
    first_entered = Event()
    release_first = Event()
    second_attempted = Event()
    second_entered = Event()
    order = []

    def run_first():
        with first.preserve():
            first.set_text("first")
            order.append("first entered")
            first_entered.set()
            if not release_first.wait(timeout=1):
                raise TimeoutError("first transaction was not released")
            order.append("first exiting")

    def run_second():
        if not first_entered.wait(timeout=1):
            raise TimeoutError("first transaction did not start")
        order.append("second attempted")
        second_attempted.set()
        with second.preserve():
            order.append("second entered")
            second_entered.set()
            second.set_text("second")

    with ThreadPoolExecutor(max_workers=2) as executor:
        first_result = executor.submit(run_first)
        assert first_entered.wait(timeout=1)
        second_result = executor.submit(run_second)
        assert second_attempted.wait(timeout=1)
        try:
            assert not second_entered.wait(timeout=0.05)
        finally:
            release_first.set()
        first_result.result(timeout=1)
        second_result.result(timeout=1)

    assert order == [
        "first entered",
        "second attempted",
        "first exiting",
        "second entered",
    ]
    assert pasteboard.items[0].values == original.values


def test_active_application_uses_appkit_name_without_apple_script(monkeypatch):
    monkeypatch.setattr(
        MacActiveApplicationDetector,
        "_appkit_name",
        staticmethod(lambda: "Slack"),
    )
    detector = MacActiveApplicationDetector(
        run=lambda *args, **kwargs: (_ for _ in ()).throw(
            AssertionError("AppleScript should not run")
        )
    )

    assert detector.detect() == "Slack"


def test_active_application_falls_back_to_apple_script_app_name(monkeypatch):
    monkeypatch.setattr(
        MacActiveApplicationDetector,
        "_appkit_name",
        staticmethod(lambda: None),
    )

    calls = []

    def run(command, **kwargs):
        calls.append((command, kwargs))
        return SimpleNamespace(stdout="Safari\n")

    detector = MacActiveApplicationDetector(run=run)

    assert detector.detect() == "Safari"
    command, kwargs = calls[0]
    assert "front window" not in command[2]
    assert "return name of p" in command[2]
    assert kwargs == {"capture_output": True, "text": True, "check": True}


def test_active_application_returns_none_when_detection_fails(monkeypatch):
    monkeypatch.setattr(
        MacActiveApplicationDetector,
        "_appkit_name",
        staticmethod(lambda: None),
    )
    detector = MacActiveApplicationDetector(
        run=lambda *args, **kwargs: (_ for _ in ()).throw(RuntimeError("permission denied"))
    )

    assert detector.detect() is None
