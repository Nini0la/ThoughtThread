from __future__ import annotations

from dataclasses import replace

import pytest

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


def test_personal_wispr_hotkey_and_sample_rate_aliases(monkeypatch):
    monkeypatch.delenv("HOTKEY", raising=False)
    monkeypatch.delenv("AUDIO_SAMPLE_RATE", raising=False)
    monkeypatch.setenv("PUSH_TO_TALK_HOTKEY", "<cmd>+space")
    monkeypatch.setenv("SAMPLE_RATE_HZ", "22050")

    settings = Settings.from_env()

    assert settings.hotkey == "<cmd>+space"
    assert settings.audio_sample_rate == 22050


def test_dictation_privacy_defaults_and_excluded_applications(monkeypatch):
    monkeypatch.setenv("DICTATION_EXACT_RETENTION_DAYS", "7")
    monkeypatch.setenv("DICTATION_SUMMARY_RETENTION_DAYS", "30")
    monkeypatch.setenv("DICTATION_EXCLUDED_APPLICATIONS", "1Password, Private Notes")

    settings = Settings.from_env()

    assert settings.dictation_exact_retention_days == 7
    assert settings.dictation_summary_retention_days == 30
    assert settings.dictation_excluded_applications == ("1Password", "Private Notes")
    assert settings.excludes_dictation_content("1Password") is True
    assert settings.excludes_dictation_content("Notes") is False


@pytest.mark.parametrize(
    ("field", "value", "message"),
    [
        ("max_record_seconds", 0, "MAX_RECORD_SECONDS"),
        ("azure_request_timeout_seconds", 0, "AZURE_REQUEST_TIMEOUT_SECONDS"),
        ("dictation_exact_retention_days", -1, "DICTATION_EXACT_RETENTION_DAYS"),
        ("dictation_summary_retention_days", -1, "DICTATION_SUMMARY_RETENTION_DAYS"),
    ],
)
def test_dictation_validation_rejects_unsafe_numeric_settings(
    settings,
    field,
    value,
    message,
):
    with pytest.raises(ValueError, match=message):
        replace(settings, **{field: value}).validate_dictation()
