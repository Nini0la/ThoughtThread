from __future__ import annotations

from contextlib import contextmanager

import pytest

from src.capabilities.dictation.injection import TextInjector
from src.capabilities.dictation.routing import ModeRouter


class FakeDetector:
    def __init__(self, application):
        self.application = application

    def detect(self):
        return self.application


@pytest.mark.parametrize(
    ("application", "expected"),
    [
        ("Slack | launch", "casual_chat"),
        ("Gmail | Compose", "email"),
        ("Visual Studio Code | main.py", "technical"),
        ("Notion | Notes", "clean_prose"),
        ("Unknown App", "raw_transcript"),
        (None, "raw_transcript"),
    ],
)
def test_dictation_mode_routing(application, expected):
    route = ModeRouter(
        FakeDetector(application),
        default_mode="raw_transcript",
    ).route()

    assert route.application == application
    assert route.mode == expected


class FakeClipboard:
    def __init__(self):
        self.value = "original"
        self.values_seen = []

    def snapshot(self):
        return self.value

    def restore(self, snapshot):
        self.value = snapshot

    def get_text(self):
        return self.value

    def set_text(self, value):
        self.value = value
        self.values_seen.append(value)

    @contextmanager
    def preserve(self):
        original = self.value
        try:
            yield
        finally:
            self.value = original


class FakePasteCommand:
    def __init__(self, error=None):
        self.calls = 0
        self.error = error

    def paste_text(self):
        self.calls += 1
        if self.error:
            raise self.error


def test_dictation_injection_restores_clipboard():
    clipboard = FakeClipboard()
    paste = FakePasteCommand()
    injector = TextInjector(clipboard, paste, sleep=lambda _: None)

    assert injector.inject_text("hello") is True
    assert clipboard.values_seen == ["hello"]
    assert clipboard.value == "original"
    assert paste.calls == 1


def test_dictation_injection_settles_after_paste_before_restoring():
    events = []

    class OrderedClipboard(FakeClipboard):
        def set_text(self, value):
            events.append(("set", value))
            super().set_text(value)

        @contextmanager
        def preserve(self):
            original = self.value
            try:
                yield
            finally:
                events.append(("restore", original))
                self.value = original

    class OrderedPasteCommand(FakePasteCommand):
        def paste_text(self):
            events.append(("paste", None))
            super().paste_text()

    clipboard = OrderedClipboard()
    injector = TextInjector(
        clipboard,
        OrderedPasteCommand(),
        settle_seconds=0.01,
        post_paste_settle_seconds=0.02,
        sleep=lambda seconds: events.append(("sleep", seconds)),
    )

    assert injector.inject_text("hello") is True
    assert events == [
        ("set", "hello"),
        ("sleep", 0.01),
        ("paste", None),
        ("sleep", 0.02),
        ("restore", "original"),
    ]


def test_dictation_injection_restores_clipboard_after_failure():
    clipboard = FakeClipboard()
    injector = TextInjector(
        clipboard,
        FakePasteCommand(RuntimeError("permission denied")),
        sleep=lambda _: None,
    )

    with pytest.raises(RuntimeError, match="permission denied"):
        injector.inject_text("hello")

    assert clipboard.value == "original"
