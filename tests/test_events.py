from __future__ import annotations

import sqlite3
from datetime import datetime, timedelta, timezone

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

    started = store.append(make_event(stage="transcription_started", outcome="started"))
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
            capability="memory",
            metadata_json={
                "api_key": "should-not-be-stored",
                "nested": {
                    "authorization_token": "secret",
                    "safe": "value",
                    "token_count": 4,
                    "secretary": "Bola",
                },
            },
        )
    )

    assert event.metadata_json == {
        "api_key": "[REDACTED]",
        "nested": {
            "authorization_token": "[REDACTED]",
            "safe": "value",
            "token_count": 4,
            "secretary": "Bola",
        },
    }


def test_event_store_redacts_credentials_from_all_persisted_text(tmp_path):
    store = EventStore(tmp_path / "memory.sqlite3")

    event = store.append(
        make_event(
            raw_text="authorization: Bearer ACCEPTANCE_SECRET_SENTINEL",
            processed_text=(
                "AZURE_OPENAI_API_KEY=ACCEPTANCE_SECRET_SENTINEL "
                "AWS_SECRET_ACCESS_KEY=ACCEPTANCE_SECRET_SENTINEL"
            ),
            summary=(
                "Use Bearer ACCEPTANCE_SECRET_SENTINEL or "
                "Ocp-Apim-Subscription-Key: ACCEPTANCE_SECRET_SENTINEL"
            ),
            metadata_json={"safe": "token: ACCEPTANCE_SECRET_SENTINEL"},
        )
    )

    serialized = " ".join(
        [
            event.raw_text or "",
            event.processed_text or "",
            event.summary or "",
            str(event.metadata_json),
        ]
    )
    assert "ACCEPTANCE_SECRET_SENTINEL" not in serialized
    assert "[REDACTED]" in serialized


def test_event_store_purges_expired_exact_content_but_keeps_action_fact(tmp_path):
    store = EventStore(tmp_path / "memory.sqlite3")
    expired = (datetime.now(timezone.utc) - timedelta(seconds=1)).isoformat()
    event = store.append(make_event(summary="activity summary", retention_until=expired))

    reloaded = store.get(event.id)

    assert reloaded is not None
    assert reloaded.stage == "injection_reported_success"
    assert reloaded.raw_text is None
    assert reloaded.processed_text is None
    assert reloaded.summary is None


def test_retention_timestamps_are_compared_as_instants(tmp_path):
    store = EventStore(tmp_path / "memory.sqlite3")
    event = store.append(
        make_event(
            occurred_at="2025-12-31T23:00:00+00:00",
            retention_until="2026-01-01T01:00:00+01:00",
        )
    )

    assert store.purge_expired_content(now="2026-01-01T00:30:00+00:00") == 1
    assert store.get(event.id).raw_text is None


def test_stores_enable_sqlite_secure_delete(tmp_path):
    db_path = tmp_path / "memory.sqlite3"
    event_store = EventStore(db_path)
    memory_store = MemoryStore(db_path)

    with event_store._connect() as conn:
        assert conn.execute("PRAGMA secure_delete").fetchone()[0] == 1
    with memory_store._connect() as conn:
        assert conn.execute("PRAGMA secure_delete").fetchone()[0] == 1


def test_event_validation_rejects_invalid_outcome(tmp_path):
    store = EventStore(tmp_path / "memory.sqlite3")

    with pytest.raises(ValueError, match="Invalid event outcome"):
        store.append(make_event(outcome="probably"))


def test_event_validation_rejects_future_timestamps(tmp_path):
    store = EventStore(tmp_path / "memory.sqlite3")
    future = (datetime.now(timezone.utc) + timedelta(days=1)).isoformat()

    with pytest.raises(ValueError, match="cannot be in the future"):
        store.append(make_event(occurred_at=future))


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
    assert first.cleaned_text == "Used dictation in Slack."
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


def test_successful_intermediate_dictation_stage_is_not_projected(tmp_path):
    db_path = tmp_path / "memory.sqlite3"
    event_store = EventStore(db_path)
    memory_store = MemoryStore(db_path)
    event = event_store.append(make_event(stage="transcribed", outcome="succeeded"))

    assert EventProjector(memory_store).project_dictation(event) is None
    assert memory_store.recent_entries() == []


def test_pending_successful_dictation_event_can_be_reprocessed(tmp_path):
    db_path = tmp_path / "memory.sqlite3"
    memory_store = MemoryStore(db_path)
    event_store = EventStore(db_path)
    event = event_store.append(make_event(summary="Recovered context"))
    projector = EventProjector(memory_store)

    assert projector.reprocess_pending(event_store) == 1
    assert projector.reprocess_pending(event_store) == 0
    projected = memory_store.get_entry_by_source_event_id(event.id)
    assert projected is not None
    assert projected.cleaned_text == "Used dictation in Slack."


def test_projected_summary_expires_independently(tmp_path):
    db_path = tmp_path / "memory.sqlite3"
    memory_store = MemoryStore(db_path)
    event_store = EventStore(db_path)
    occurred_at = datetime.now(timezone.utc).isoformat()
    event = event_store.append(make_event(occurred_at=occurred_at))
    projected = EventProjector(
        memory_store,
        summary_retention_days=30,
    ).project_dictation(event)

    assert projected is not None
    expected = datetime.fromisoformat(occurred_at) + timedelta(days=30)
    assert datetime.fromisoformat(projected.retention_until or "") == expected
    assert memory_store.purge_expired(now=(expected + timedelta(seconds=1)).isoformat()) == 1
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
    assert entry.retention_until is None


def test_existing_dictation_event_gets_bounded_retention_on_reopen(tmp_path):
    db_path = tmp_path / "legacy-events.sqlite3"
    EventStore(db_path)
    occurred = datetime.now(timezone.utc) - timedelta(days=1)
    with sqlite3.connect(db_path) as conn:
        conn.execute(
            """
            INSERT INTO events (
                interaction_id, occurred_at, source, capability, event_type,
                stage, outcome, application, raw_text, processed_text,
                summary, retention_until, error_category, metadata_json,
                idempotency_key
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, NULL, NULL, '{}', NULL)
            """,
            (
                "legacy-dictation",
                occurred.isoformat(),
                "push_to_talk",
                "dictation",
                "dictation_action",
                "injection_reported_success",
                "succeeded",
                "Slack",
                "legacy raw",
                "legacy polished",
                "legacy exact summary",
            ),
        )

    migrated = EventStore(db_path).for_interaction("legacy-dictation")[0]

    assert migrated.raw_text == "legacy raw"
    expected = occurred + timedelta(days=7)
    assert datetime.fromisoformat(migrated.retention_until or "") == expected


def test_existing_excluded_dictation_content_is_removed_on_reopen(tmp_path):
    db_path = tmp_path / "legacy-excluded.sqlite3"
    EventStore(db_path)
    with sqlite3.connect(db_path) as conn:
        conn.execute(
            """
            INSERT INTO events (
                interaction_id, occurred_at, source, capability, event_type,
                stage, outcome, application, raw_text, processed_text,
                summary, retention_until, error_category, metadata_json,
                idempotency_key
            ) VALUES ('excluded', ?, 'push_to_talk', 'dictation',
                'dictation_action', 'injection_reported_success', 'succeeded',
                '1Password', 'secret raw', 'secret processed', 'secret summary',
                ?, NULL, '{"transcript":"METADATA_CONTENT_SENTINEL"}', NULL)
            """,
            (
                datetime.now(timezone.utc).isoformat(),
                (datetime.now(timezone.utc) + timedelta(days=7)).isoformat(),
            ),
        )

    migrated = EventStore(
        db_path,
        excluded_applications=("1Password",),
    ).for_interaction("excluded")[0]

    assert migrated.raw_text is None
    assert migrated.processed_text is None
    assert migrated.summary is None
    assert migrated.metadata_json == {}


def test_existing_dictation_projection_becomes_content_free_and_bounded(tmp_path):
    db_path = tmp_path / "legacy-projection.sqlite3"
    MemoryStore(db_path)
    created = datetime.now(timezone.utc) - timedelta(days=1)
    with sqlite3.connect(db_path) as conn:
        conn.execute(
            """
            INSERT INTO entries (
                created_at, raw_transcript, cleaned_text, entry_type, status,
                due_at, tags, metadata_json, source_event_id, retention_until
            ) VALUES (?, 'legacy exact', 'legacy exact', 'CONTEXT', 'open',
                NULL, '[]', ?, 42, NULL)
            """,
            (
                created.isoformat(),
                '{"projection":"dictation-v1","application":"Slack"}',
            ),
        )

    migrated = MemoryStore(db_path).get_entry_by_source_event_id(42)

    assert migrated is not None
    assert migrated.cleaned_text == "Used dictation in Slack."
    expected = created + timedelta(days=30)
    assert datetime.fromisoformat(migrated.retention_until or "") == expected


def test_existing_non_null_projection_retention_is_capped_and_content_removed(tmp_path):
    db_path = tmp_path / "legacy-non-null-projection.sqlite3"
    MemoryStore(db_path)
    created = datetime.now(timezone.utc) - timedelta(days=1)
    too_late = created + timedelta(days=90)
    with sqlite3.connect(db_path) as conn:
        conn.execute(
            """
            INSERT INTO entries (
                created_at, raw_transcript, cleaned_text, entry_type, status,
                due_at, tags, metadata_json, source_event_id, retention_until
            ) VALUES (?, 'NONNULL_EXACT_SENTINEL', 'NONNULL_EXACT_SENTINEL',
                'CONTEXT', 'open', NULL, '[]', ?, 43, ?)
            """,
            (
                created.isoformat(),
                '{"projection":"dictation-v1","application":"Slack"}',
                too_late.isoformat(),
            ),
        )

    migrated = MemoryStore(db_path).get_entry_by_source_event_id(43)

    assert migrated is not None
    assert migrated.cleaned_text == "Used dictation in Slack."
    assert datetime.fromisoformat(migrated.retention_until or "") == (created + timedelta(days=30))
