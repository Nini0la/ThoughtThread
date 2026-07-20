from __future__ import annotations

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

    assert calls == ["start", "end"]
