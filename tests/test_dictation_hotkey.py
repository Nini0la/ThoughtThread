from __future__ import annotations

import logging
import threading

import pytest
from pynput import keyboard

from src.capabilities.dictation.hotkey import (
    PushToTalkHotkeyListener,
    parse_hotkey,
)


def test_push_to_talk_parser_normalizes_aliases():
    assert parse_hotkey("<control> + <option> + SPACE") == {
        "ctrl",
        "alt",
        "space",
    }


def test_push_to_talk_parser_rejects_empty_value():
    with pytest.raises(ValueError, match="cannot be empty"):
        parse_hotkey(" + ")


def test_push_to_talk_callbacks_fire_once_per_hold():
    calls = []
    listener = PushToTalkHotkeyListener(
        "<ctrl>+<shift>+space",
        lambda: calls.append("start"),
        lambda: calls.append("end"),
    )

    listener._on_press(keyboard.Key.ctrl)
    listener._on_press(keyboard.Key.shift)
    listener._on_press(keyboard.Key.space)
    listener._on_press(keyboard.Key.space)
    listener._on_release(keyboard.Key.space)
    listener._on_release(keyboard.Key.shift)
    listener.stop()

    assert calls == ["start", "end"]


def test_slow_start_callback_preserves_press_release_order():
    start_called = threading.Event()
    release_start = threading.Event()
    end_called = threading.Event()

    def on_hold_start():
        start_called.set()
        release_start.wait()

    listener = PushToTalkHotkeyListener(
        "space",
        on_hold_start,
        end_called.set,
    )
    listener._on_press(keyboard.Key.space)

    try:
        assert start_called.wait(timeout=1)
        listener._on_release(keyboard.Key.space)
        assert not end_called.wait(timeout=0.05)
    finally:
        release_start.set()
        listener.stop()

    assert end_called.is_set()


def test_slow_end_callback_preserves_next_hold_order():
    start_called = threading.Event()
    end_called = threading.Event()
    release_end = threading.Event()

    def on_hold_end():
        end_called.set()
        release_end.wait()

    listener = PushToTalkHotkeyListener(
        "space",
        start_called.set,
        on_hold_end,
    )
    listener._on_press(keyboard.Key.space)
    assert start_called.wait(timeout=1)
    start_called.clear()
    listener._on_release(keyboard.Key.space)

    try:
        assert end_called.wait(timeout=1)
        listener._on_press(keyboard.Key.space)
        assert not start_called.wait(timeout=0.05)
    finally:
        release_end.set()
        listener.stop()

    assert start_called.is_set()


def test_callback_exceptions_are_logged_and_listener_state_survives(caplog):
    calls = []

    def on_hold_start():
        calls.append("start")
        raise RuntimeError("start failed")

    def on_hold_end():
        calls.append("end")
        raise RuntimeError("end failed")

    listener = PushToTalkHotkeyListener("space", on_hold_start, on_hold_end)

    with caplog.at_level(logging.ERROR):
        for _ in range(2):
            listener._on_press(keyboard.Key.space)
            listener._on_press(keyboard.Key.space)
            listener._on_release(keyboard.Key.space)
            listener._on_release(keyboard.Key.space)
    listener.stop()

    assert calls == ["start", "end", "start", "end"]
    assert [record.getMessage() for record in caplog.records] == [
        "Push-to-talk hold start callback failed (RuntimeError).",
        "Push-to-talk hold end callback failed (RuntimeError).",
        "Push-to-talk hold start callback failed (RuntimeError).",
        "Push-to-talk hold end callback failed (RuntimeError).",
    ]
