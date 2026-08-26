from __future__ import annotations

from types import SimpleNamespace

import pytest

from src.capabilities.dictation.rewrite import RewriteService
from src.capabilities.dictation.transcription import TranscriptionService


class SequencedCall:
    def __init__(self, results):
        self.results = list(results)
        self.calls = []

    def create(self, **kwargs):
        self.calls.append(kwargs)
        result = self.results.pop(0)
        if isinstance(result, Exception):
            raise result
        return result


def transcription_client(*results):
    call = SequencedCall(results)
    return SimpleNamespace(audio=SimpleNamespace(transcriptions=call)), call


def rewrite_client(*results):
    call = SequencedCall(results)
    return SimpleNamespace(chat=SimpleNamespace(completions=call)), call


def test_dictation_transcription_strips_text_and_uses_deployment(
    tmp_path,
    settings,
):
    path = tmp_path / "audio.wav"
    path.write_bytes(b"wav")
    client, call = transcription_client(SimpleNamespace(text="  hello world  "))
    service = TranscriptionService(settings, client=client)

    assert service.transcribe_file(path) == "hello world"
    assert call.calls[0]["model"] == "whisper"


def test_dictation_transcription_retries_empty_response(tmp_path, settings):
    path = tmp_path / "audio.wav"
    path.write_bytes(b"wav")
    client, call = transcription_client(
        SimpleNamespace(text=""),
        SimpleNamespace(text="recovered"),
    )
    sleeps = []
    service = TranscriptionService(settings, client=client, sleep=sleeps.append)

    assert service.transcribe_file(path) == "recovered"
    assert len(call.calls) == 2
    assert sleeps == [0.25]


def test_dictation_transcription_reports_terminal_failure(tmp_path, settings):
    path = tmp_path / "audio.wav"
    path.write_bytes(b"wav")
    client, _ = transcription_client(
        RuntimeError("one"),
        RuntimeError("two"),
        RuntimeError("three"),
    )
    service = TranscriptionService(settings, client=client, sleep=lambda _: None)

    with pytest.raises(RuntimeError, match="after 3 attempts"):
        service.transcribe_file(path)


def test_terminal_service_errors_do_not_expose_downstream_secret(tmp_path, settings):
    path = tmp_path / "audio.wav"
    path.write_bytes(b"wav")
    secret = "Bearer ACCEPTANCE_SECRET_SENTINEL"
    transcription, _ = transcription_client(*[RuntimeError(secret)] * 3)
    rewriting, _ = rewrite_client(*[RuntimeError(secret)] * 3)

    with pytest.raises(RuntimeError) as transcription_error:
        TranscriptionService(
            settings,
            client=transcription,
            sleep=lambda _: None,
        ).transcribe_file(path)
    with pytest.raises(RuntimeError) as rewrite_error:
        RewriteService(
            settings,
            client=rewriting,
            sleep=lambda _: None,
        ).rewrite("text", "email")

    assert "ACCEPTANCE_SECRET_SENTINEL" not in str(transcription_error.value)
    assert "ACCEPTANCE_SECRET_SENTINEL" not in str(rewrite_error.value)


def test_raw_rewrite_bypasses_azure(settings):
    client, call = rewrite_client()
    service = RewriteService(settings, client=client)

    assert service.rewrite("leave this alone", "raw_transcript") == "leave this alone"
    assert call.calls == []


def test_rewrite_uses_mode_prompt(settings):
    completion = SimpleNamespace(
        choices=[
            SimpleNamespace(
                message=SimpleNamespace(content="  polished text  "),
            )
        ]
    )
    client, call = rewrite_client(completion)
    service = RewriteService(settings, client=client)

    assert service.rewrite("spoken text", "email") == "polished text"
    assert call.calls[0]["model"] == "gpt"
    assert "Mode: email" in call.calls[0]["messages"][1]["content"]
