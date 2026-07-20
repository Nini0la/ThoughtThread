from __future__ import annotations

from dataclasses import replace

from src.capabilities.dictation.routing import DictationRoute
from src.capabilities.dictation.service import DictationService
from src.events import EventProjector, EventStore
from src.memory_store import MemoryStore


class FakeRecorder:
    def __init__(self, path):
        self.path = path
        self.started = False
        self.is_recording = False
        self.cleaned = []

    def start(self):
        self.started = True
        self.is_recording = True

    def stop_and_save(self):
        self.is_recording = False
        return self.path

    def cleanup_file(self, path):
        self.cleaned.append(path)


class FakeTranscriber:
    def __init__(self, result="raw transcript", error=None):
        self.result = result
        self.error = error

    def transcribe_file(self, path):
        if self.error:
            raise self.error
        return self.result


class FakeRewriter:
    def __init__(self, result="polished text", error=None):
        self.result = result
        self.error = error

    def rewrite(self, transcript, mode):
        if self.error:
            raise self.error
        return self.result


class FakeRouter:
    def route(self):
        return DictationRoute("Slack | Launch", "casual_chat")


class FakeInjector:
    def __init__(self, error=None):
        self.injected = []
        self.error = error

    def inject_text(self, text):
        if self.error:
            raise self.error
        self.injected.append(text)
        return bool(text.strip())


class FailingEventStore:
    def append(self, event):
        raise RuntimeError("database unavailable")


class FailingProjector:
    def project_dictation(self, event):
        raise RuntimeError("projection unavailable")


def build_service(
    settings,
    tmp_path,
    *,
    transcriber=None,
    rewriter=None,
    injector=None,
):
    path = tmp_path / "audio.wav"
    path.write_bytes(b"wav")
    recorder = FakeRecorder(path)
    transcriber = transcriber or FakeTranscriber()
    rewriter = rewriter or FakeRewriter()
    injector = injector or FakeInjector()
    event_store = EventStore(settings.memory_db_path)
    memory_store = MemoryStore(settings.memory_db_path)
    service = DictationService(
        settings,
        recorder,
        transcriber,
        rewriter,
        FakeRouter(),
        injector,
        event_store,
        EventProjector(memory_store),
    )
    return service, recorder, injector, event_store, memory_store, path


def test_dictation_success_records_evidence_and_retrievable_projection(
    settings,
    tmp_path,
):
    service, recorder, injector, events, memories, path = build_service(
        settings,
        tmp_path,
    )

    service.on_hold_start()
    service.process_current_recording()

    assert recorder.started is True
    assert recorder.cleaned == [path]
    assert injector.injected == ["polished text"]
    stages = events.recent(limit=10)
    assert {event.stage for event in stages} >= {
        "recording",
        "audio_captured",
        "transcribed",
        "rewritten",
        "injection_reported_success",
    }
    final = next(
        event
        for event in stages
        if event.stage == "injection_reported_success"
    )
    assert final.outcome == "succeeded"
    assert final.application == "Slack | Launch"
    assert final.metadata_json["mode"] == "casual_chat"
    memory = memories.get_entry_by_source_event_id(final.id)
    assert memory is not None
    assert "Dictated in Slack | Launch" in memory.cleaned_text


def test_dictation_rewrite_failure_falls_back_to_raw_and_still_projects(
    settings,
    tmp_path,
):
    service, recorder, injector, events, memories, path = build_service(
        settings,
        tmp_path,
        rewriter=FakeRewriter(error=RuntimeError("rewrite unavailable")),
    )
    service.on_hold_start()

    service.process_current_recording()

    assert injector.injected == ["raw transcript"]
    assert recorder.cleaned == [path]
    rewrite_event = next(
        event for event in events.recent() if event.stage == "rewritten"
    )
    assert rewrite_event.outcome == "failed"
    final = next(
        event
        for event in events.recent()
        if event.stage == "injection_reported_success"
    )
    assert final.metadata_json["rewrite_fallback"] is True
    assert memories.get_entry_by_source_event_id(final.id) is not None


def test_dictation_transcription_failure_cleans_audio_without_projection(
    settings,
    tmp_path,
):
    service, recorder, injector, events, memories, path = build_service(
        settings,
        tmp_path,
        transcriber=FakeTranscriber(error=RuntimeError("offline")),
    )
    service.on_hold_start()

    service.process_current_recording()

    assert injector.injected == []
    assert recorder.cleaned == [path]
    failure = events.recent()[0]
    assert failure.stage == "transcription"
    assert failure.outcome == "failed"
    assert memories.recent_entries() == []


def test_dictation_injection_failure_does_not_claim_success(
    settings,
    tmp_path,
):
    service, recorder, _, events, memories, path = build_service(
        settings,
        tmp_path,
        injector=FakeInjector(error=RuntimeError("accessibility denied")),
    )
    service.on_hold_start()

    service.process_current_recording()

    assert recorder.cleaned == [path]
    assert all(
        event.stage != "injection_reported_success"
        for event in events.recent()
    )
    assert events.recent()[0].stage == "injection"
    assert memories.recent_entries() == []


def test_disabled_polishing_inserts_raw_transcript(settings, tmp_path):
    settings = replace(settings, enable_polishing=False)
    service, _, injector, events, _, _ = build_service(settings, tmp_path)
    service.on_hold_start()

    service.process_current_recording()

    assert injector.injected == ["raw transcript"]
    assert all(event.stage != "rewritten" for event in events.recent())


def test_event_store_failure_does_not_block_dictation(settings, tmp_path):
    path = tmp_path / "audio.wav"
    path.write_bytes(b"wav")
    recorder = FakeRecorder(path)
    injector = FakeInjector()
    service = DictationService(
        settings,
        recorder,
        FakeTranscriber(),
        FakeRewriter(),
        FakeRouter(),
        injector,
        FailingEventStore(),
        FailingProjector(),
    )

    service.on_hold_start()
    service.process_current_recording()

    assert injector.injected == ["polished text"]
    assert recorder.cleaned == [path]


def test_projection_failure_does_not_change_insertion_success(settings, tmp_path):
    path = tmp_path / "audio.wav"
    path.write_bytes(b"wav")
    recorder = FakeRecorder(path)
    injector = FakeInjector()
    events = EventStore(settings.memory_db_path)
    service = DictationService(
        settings,
        recorder,
        FakeTranscriber(),
        FakeRewriter(),
        FakeRouter(),
        injector,
        events,
        FailingProjector(),
    )

    service.on_hold_start()
    service.process_current_recording()

    assert injector.injected == ["polished text"]
    final = next(
        event
        for event in events.recent()
        if event.stage == "injection_reported_success"
    )
    assert final.outcome == "succeeded"
