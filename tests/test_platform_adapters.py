from __future__ import annotations

from contextlib import contextmanager

import pytest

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
