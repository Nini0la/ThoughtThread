from __future__ import annotations

from src.config import Settings


def test_read_aloud_settings_have_local_defaults(monkeypatch):
    for name in (
        "READ_ALOUD_HOTKEY",
        "READ_ALOUD_STOP_HOTKEY",
        "SPEECH_VOICE",
        "SPEECH_RATE",
    ):
        monkeypatch.delenv(name, raising=False)

    settings = Settings.from_env()

    assert settings.read_aloud_hotkey == "<ctrl>+<shift>+r"
    assert settings.read_aloud_stop_hotkey == "<ctrl>+<shift>+x"
    assert settings.speech_voice is None
    assert settings.speech_rate is None


def test_read_aloud_settings_accept_voice_and_rate(monkeypatch):
    monkeypatch.setenv("SPEECH_VOICE", "Samantha")
    monkeypatch.setenv("SPEECH_RATE", "190")

    settings = Settings.from_env()

    assert settings.speech_voice == "Samantha"
    assert settings.speech_rate == 190
