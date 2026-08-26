from __future__ import annotations

import sqlite3
import threading
import time
from dataclasses import replace
from datetime import datetime, timedelta, timezone

from src.capabilities.dictation.routing import DictationRoute
from src.capabilities.dictation.service import DictationService
from src.events import EventProjector, EventStore, NewInteractionEvent
from src.memory_store import MemoryStore, NewMemoryEntry
from src.retention import RetentionService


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


class BlockingTranscriber:
    def __init__(self):
        self.started = threading.Event()
        self.release = threading.Event()

    def transcribe_file(self, path):
        self.started.set()
        if not self.release.wait(timeout=2):
            raise TimeoutError("test did not release transcription")
        return "raw transcript"


class FakeRewriter:
    def __init__(self, result="polished text", error=None):
        self.result = result
        self.error = error

    def rewrite(self, transcript, mode):
        if self.error:
            raise self.error
        return self.result


class FakeRouter:
    def __init__(self, *routes):
        self.routes = list(routes) or [DictationRoute("Slack | Launch", "casual_chat")]

    def route(self):
        if len(self.routes) > 1:
            return self.routes.pop(0)
        return self.routes[0]


class FakeInjector:
    def __init__(self, error=None):
        self.injected = []
        self.error = error

    def inject_text(self, text, *, paste_guard=None):
        if self.error:
            raise self.error
        if paste_guard is None:
            self.injected.append(text)
        else:
            with paste_guard():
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
    router=None,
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
        router or FakeRouter(),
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
    final = next(event for event in stages if event.stage == "injection_reported_success")
    assert final.outcome == "succeeded"
    assert final.application == "Slack | Launch"
    assert final.metadata_json["mode"] == "casual_chat"
    assert final.metadata_json["content_policy"] == "exact_7_days"
    expected_expiry = datetime.now(timezone.utc) + timedelta(days=7)
    actual_expiry = datetime.fromisoformat(final.retention_until or "")
    assert abs((actual_expiry - expected_expiry).total_seconds()) < 5
    memory = memories.get_entry_by_source_event_id(final.id)
    assert memory is not None
    assert memory.cleaned_text == "Used dictation in Slack | Launch."
    assert "polished text" not in memory.cleaned_text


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
    rewrite_event = next(event for event in events.recent() if event.stage == "rewritten")
    assert rewrite_event.outcome == "failed"
    final = next(event for event in events.recent() if event.stage == "injection_reported_success")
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
    assert all(event.stage != "injection_reported_success" for event in events.recent())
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
    final = next(event for event in events.recent() if event.stage == "injection_reported_success")
    assert final.outcome == "succeeded"


def test_excluded_application_stores_metadata_without_dictated_content(
    settings,
    tmp_path,
):
    settings = replace(
        settings,
        dictation_excluded_applications=("slack",),
    )
    service, _, injector, events, memories, _ = build_service(settings, tmp_path)
    service.on_hold_start()

    service.process_current_recording()

    assert injector.injected == ["polished text"]
    dictation_events = events.recent(limit=10)
    assert all(event.raw_text is None for event in dictation_events)
    assert all(event.processed_text is None for event in dictation_events)
    final = next(event for event in dictation_events if event.stage == "injection_reported_success")
    assert final.summary is None
    assert final.retention_until is None
    assert final.metadata_json["content_policy"] == "metadata_only"
    memory = memories.get_entry_by_source_event_id(final.id)
    assert memory is not None
    assert memory.cleaned_text == "Used dictation in Slack | Launch."
    assert "raw transcript" not in memory.cleaned_text
    assert "polished text" not in memory.cleaned_text


def test_focus_change_before_injection_aborts_without_false_success(settings, tmp_path):
    router = FakeRouter(
        DictationRoute("Slack", "casual_chat"),
        DictationRoute("Safari", "clean_prose"),
    )
    service, recorder, injector, events, memories, path = build_service(
        settings,
        tmp_path,
        router=router,
    )
    service.on_hold_start()

    service.process_current_recording()

    assert injector.injected == []
    assert recorder.cleaned == [path]
    failure = events.recent()[0]
    assert failure.stage == "injection"
    assert failure.error_category == "FocusedApplicationChangedError"
    assert memories.recent_entries() == []


def test_window_change_in_same_application_aborts_before_injection(settings, tmp_path):
    router = FakeRouter(
        DictationRoute("Slack", "casual_chat", "123:window-1"),
        DictationRoute("Slack", "casual_chat", "123:window-2"),
    )
    service, _, injector, events, memories, _ = build_service(
        settings,
        tmp_path,
        router=router,
    )
    service.on_hold_start()

    service.process_current_recording()

    assert injector.injected == []
    assert events.recent()[0].error_category == "FocusedApplicationChangedError"
    assert memories.recent_entries() == []


def test_overlapping_hold_is_cancelled_without_replacing_active_capture(settings, tmp_path):
    service, recorder, _, events, _, _ = build_service(settings, tmp_path)

    service.on_hold_start()
    service.on_hold_start()
    service.process_current_recording()

    assert recorder.started is True
    stages = events.recent(limit=20)
    assert sum(event.stage == "recording" for event in stages) == 1
    assert any(
        event.stage == "overlapping_capture" and event.outcome == "cancelled" for event in stages
    )


def test_shutdown_cancels_active_capture_and_cleans_audio(settings, tmp_path):
    service, recorder, injector, events, _, path = build_service(settings, tmp_path)
    service.on_hold_start()

    service.shutdown()

    assert injector.injected == []
    assert recorder.cleaned == [path]
    assert any(
        event.stage == "shutdown_capture" and event.outcome == "cancelled"
        for event in events.recent()
    )


def test_shutdown_during_transcription_prevents_late_injection(settings, tmp_path):
    transcriber = BlockingTranscriber()
    service, recorder, injector, events, memories, path = build_service(
        settings,
        tmp_path,
        transcriber=transcriber,
    )
    service.on_hold_start()
    service.on_hold_end()
    assert transcriber.started.wait(timeout=1)
    shutdown = threading.Thread(target=service.shutdown)

    shutdown.start()
    assert service._shutdown_requested.wait(timeout=1)
    transcriber.release.set()
    shutdown.join(timeout=2)

    assert not shutdown.is_alive()
    assert injector.injected == []
    assert recorder.cleaned == [path]
    assert memories.recent_entries() == []
    assert any(event.outcome == "cancelled" for event in events.recent())


def test_shutdown_during_focus_validation_prevents_injection(settings, tmp_path):
    route_entered = threading.Event()
    release_route = threading.Event()

    class BlockingValidationRouter:
        def __init__(self):
            self.calls = 0

        def route(self):
            self.calls += 1
            if self.calls == 2:
                route_entered.set()
                if not release_route.wait(timeout=2):
                    raise TimeoutError("test did not release focus validation")
            return DictationRoute("Slack", "casual_chat")

    service, recorder, injector, events, memories, path = build_service(
        settings,
        tmp_path,
        router=BlockingValidationRouter(),
    )
    service.on_hold_start()
    processing = threading.Thread(target=service.process_current_recording)
    processing.start()
    assert route_entered.wait(timeout=1)
    shutdown = threading.Thread(target=service.shutdown)

    shutdown.start()
    assert service._shutdown_requested.wait(timeout=1)
    release_route.set()
    processing.join(timeout=2)
    shutdown.join(timeout=2)

    assert injector.injected == []
    assert recorder.cleaned == [path]
    assert memories.recent_entries() == []
    assert not any(event.stage == "injection_reported_success" for event in events.recent())


def test_service_rejects_new_capture_after_shutdown(settings, tmp_path):
    service, recorder, injector, _, _, _ = build_service(settings, tmp_path)

    service.shutdown()
    service.on_hold_start()

    assert recorder.started is False
    assert injector.injected == []


def test_release_during_recorder_start_does_not_abandon_microphone(settings, tmp_path):
    path = tmp_path / "audio.wav"
    path.write_bytes(b"wav")

    class BlockingStartRecorder(FakeRecorder):
        def __init__(self, audio_path):
            super().__init__(audio_path)
            self.start_entered = threading.Event()
            self.release_start = threading.Event()

        def start(self):
            self.start_entered.set()
            if not self.release_start.wait(timeout=2):
                raise TimeoutError("test did not release recorder start")
            super().start()

    recorder = BlockingStartRecorder(path)
    events = EventStore(settings.memory_db_path)
    memories = MemoryStore(settings.memory_db_path)
    service = DictationService(
        settings,
        recorder,
        FakeTranscriber(),
        FakeRewriter(),
        FakeRouter(),
        FakeInjector(),
        events,
        EventProjector(memories),
    )
    starting = threading.Thread(target=service.on_hold_start)
    starting.start()
    assert recorder.start_entered.wait(timeout=1)

    service.on_hold_end()
    recorder.release_start.set()
    starting.join(timeout=1)
    deadline = time.monotonic() + 1
    while not recorder.cleaned and time.monotonic() < deadline:
        time.sleep(0.01)
    service.shutdown()

    assert not starting.is_alive()
    assert recorder.is_recording is False
    assert recorder.cleaned == [path]


def test_shutdown_waits_for_startup_capture_cleanup(settings, tmp_path):
    path = tmp_path / "audio.wav"
    path.write_bytes(b"wav")

    class BlockingStartRecorder(FakeRecorder):
        def __init__(self, audio_path):
            super().__init__(audio_path)
            self.start_entered = threading.Event()
            self.release_start = threading.Event()

        def start(self):
            self.start_entered.set()
            if not self.release_start.wait(timeout=2):
                raise TimeoutError("test did not release recorder start")
            super().start()

    recorder = BlockingStartRecorder(path)
    events = EventStore(settings.memory_db_path)
    memories = MemoryStore(settings.memory_db_path)
    service = DictationService(
        settings,
        recorder,
        FakeTranscriber(),
        FakeRewriter(),
        FakeRouter(),
        FakeInjector(),
        events,
        EventProjector(memories),
    )
    starting = threading.Thread(target=service.on_hold_start)
    starting.start()
    assert recorder.start_entered.wait(timeout=1)
    shutdown = threading.Thread(target=service.shutdown)
    shutdown.start()
    assert service._shutdown_requested.wait(timeout=1)

    recorder.release_start.set()
    starting.join(timeout=2)
    shutdown.join(timeout=2)

    assert not starting.is_alive()
    assert not shutdown.is_alive()
    assert recorder.is_recording is False
    assert recorder.cleaned == [path]


def test_unknown_application_fails_closed_before_transcription(settings, tmp_path):
    transcriber = FakeTranscriber()
    service, recorder, injector, events, memories, path = build_service(
        settings,
        tmp_path,
        transcriber=transcriber,
        router=FakeRouter(DictationRoute(None, "clean_prose")),
    )
    service.on_hold_start()

    service.process_current_recording()

    assert injector.injected == []
    assert recorder.cleaned == [path]
    failure = events.recent()[0]
    assert failure.stage == "routing"
    assert failure.raw_text is None
    assert memories.recent_entries() == []


def test_retention_worker_purges_expired_data_without_a_read(settings, tmp_path):
    settings = replace(settings, retention_cleanup_interval_seconds=0.01)
    service, _, _, events, memories, _ = build_service(settings, tmp_path)
    expired = (datetime.now(timezone.utc) - timedelta(seconds=1)).isoformat()
    event = events.append(make_expired_event(expired))
    entry = memories.add_entry(
        NewMemoryEntry(
            raw_transcript="expired summary",
            cleaned_text="expired summary",
            entry_type="CONTEXT",
            retention_until=expired,
        )
    )

    retention = RetentionService(
        events,
        memories,
        interval_seconds=settings.retention_cleanup_interval_seconds,
    )
    retention.start()
    deadline = time.monotonic() + 1
    while time.monotonic() < deadline:
        with sqlite3.connect(settings.memory_db_path) as conn:
            event_text = conn.execute(
                "SELECT raw_text FROM events WHERE id = ?", (event.id,)
            ).fetchone()[0]
            memory_count = conn.execute(
                "SELECT count(*) FROM entries WHERE id = ?", (entry.id,)
            ).fetchone()[0]
        if event_text is None and memory_count == 0:
            break
        time.sleep(0.01)
    retention.stop()
    service.shutdown()

    assert event_text is None
    assert memory_count == 0


def make_expired_event(retention_until):
    return NewInteractionEvent(
        interaction_id="expired-event",
        source="push_to_talk",
        capability="dictation",
        event_type="dictation_action",
        stage="injection_reported_success",
        outcome="succeeded",
        application="Slack",
        raw_text="expired exact text",
        retention_until=retention_until,
    )
