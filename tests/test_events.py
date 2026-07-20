from __future__ import annotations

import sqlite3

import pytest

from src.events import EventProjector, EventStore, NewInteractionEvent
from src.memory_store import MemoryStore


def make_event(**overrides):
    values = {
        "interaction_id": "interaction-1",
        "source": "push_to_talk",
        "capability": "dictation",
        "event_type": "dictation_action",
        "stage": "injection_reported_success",
        "outcome": "succeeded",
        "application": "Slack",
        "raw_text": "spoken text",
        "processed_text": "Polished text",
    }
    values.update(overrides)
    return NewInteractionEvent(**values)


def test_event_store_appends_immutable_interaction_stages(tmp_path):
    store = EventStore(tmp_path / "memory.sqlite3")

    started = store.append(
        make_event(stage="transcription_started", outcome="started")
    )
    completed = store.append(make_event())

    events = store.for_interaction("interaction-1")
    assert [event.id for event in events] == [started.id, completed.id]
    assert [event.stage for event in events] == [
        "transcription_started",
        "injection_reported_success",
    ]


def test_event_store_idempotency_returns_original_event(tmp_path):
    store = EventStore(tmp_path / "memory.sqlite3")

    first = store.append(make_event(idempotency_key="interaction-1:injected"))
    repeated = store.append(
        make_event(
            idempotency_key="interaction-1:injected",
            processed_text="different retry payload",
        )
    )

    assert repeated == first
    assert len(store.for_interaction("interaction-1")) == 1


def test_event_store_redacts_sensitive_metadata_recursively(tmp_path):
    store = EventStore(tmp_path / "memory.sqlite3")

    event = store.append(
        make_event(
            metadata_json={
                "api_key": "should-not-be-stored",
                "nested": {"authorization_token": "secret", "safe": "value"},
            }
        )
    )

    assert event.metadata_json == {
        "api_key": "[REDACTED]",
        "nested": {"authorization_token": "[REDACTED]", "safe": "value"},
    }


def test_event_validation_rejects_invalid_outcome(tmp_path):
    store = EventStore(tmp_path / "memory.sqlite3")

    with pytest.raises(ValueError, match="Invalid event outcome"):
        store.append(make_event(outcome="probably"))


def test_dictation_projection_is_idempotent_and_linked(tmp_path):
    db_path = tmp_path / "memory.sqlite3"
    event_store = EventStore(db_path)
    memory_store = MemoryStore(db_path)
    event = event_store.append(make_event(summary="Drafted a launch update in Slack."))
    projector = EventProjector(memory_store)

    first = projector.project_dictation(event)
    repeated = projector.project_dictation(event)

    assert first is not None
    assert repeated == first
    assert first.source_event_id == event.id
    assert first.cleaned_text == "Drafted a launch update in Slack."
    assert len(memory_store.recent_entries()) == 1


def test_failed_dictation_is_not_projected_to_memory(tmp_path):
    db_path = tmp_path / "memory.sqlite3"
    event_store = EventStore(db_path)
    memory_store = MemoryStore(db_path)
    event = event_store.append(
        make_event(
            stage="transcription",
            outcome="failed",
            error_category="transcription_failed",
        )
    )

    assert EventProjector(memory_store).project_dictation(event) is None
    assert memory_store.recent_entries() == []


def test_existing_entries_database_is_migrated_additively(tmp_path):
    db_path = tmp_path / "legacy.sqlite3"
    with sqlite3.connect(db_path) as conn:
        conn.execute(
            """
            CREATE TABLE entries (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                created_at TEXT NOT NULL,
                raw_transcript TEXT NOT NULL,
                cleaned_text TEXT NOT NULL,
                entry_type TEXT NOT NULL,
                status TEXT NOT NULL,
                due_at TEXT,
                tags TEXT NOT NULL DEFAULT '[]',
                metadata_json TEXT NOT NULL DEFAULT '{}'
            )
            """
        )
        conn.execute(
            """
            INSERT INTO entries (
                created_at, raw_transcript, cleaned_text, entry_type,
                status, due_at, tags, metadata_json
            )
            VALUES (
                '2026-01-01T00:00:00+00:00', 'legacy thought',
                'legacy thought', 'NOTE', 'open', NULL, '[]', '{}'
            )
            """
        )

    store = MemoryStore(db_path)

    entry = store.get_entry(1)
    assert entry is not None
    assert entry.cleaned_text == "legacy thought"
    assert entry.source_event_id is None
