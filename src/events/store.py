from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from src.events.models import (
    VALID_OUTCOMES,
    InteractionEvent,
    NewInteractionEvent,
)


_SENSITIVE_KEY_PARTS = (
    "api_key",
    "apikey",
    "authorization",
    "password",
    "secret",
    "token",
)


class EventStore:
    def __init__(self, db_path: str | Path) -> None:
        self.db_path = Path(db_path)
        if self.db_path.parent and str(self.db_path.parent) != ".":
            self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    interaction_id TEXT NOT NULL,
                    occurred_at TEXT NOT NULL,
                    source TEXT NOT NULL,
                    capability TEXT NOT NULL,
                    event_type TEXT NOT NULL,
                    stage TEXT NOT NULL,
                    outcome TEXT NOT NULL,
                    application TEXT,
                    raw_text TEXT,
                    processed_text TEXT,
                    summary TEXT,
                    retention_until TEXT,
                    error_category TEXT,
                    metadata_json TEXT NOT NULL DEFAULT '{}',
                    idempotency_key TEXT
                )
                """
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_events_interaction "
                "ON events(interaction_id, id)"
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_events_occurred_at "
                "ON events(occurred_at)"
            )
            conn.execute(
                "CREATE UNIQUE INDEX IF NOT EXISTS idx_events_idempotency "
                "ON events(idempotency_key) WHERE idempotency_key IS NOT NULL"
            )

    def append(self, event: NewInteractionEvent) -> InteractionEvent:
        _validate_event(event)
        metadata = _redact(event.metadata_json or {})
        occurred_at = event.occurred_at or datetime.now(timezone.utc).isoformat()
        with self._connect() as conn:
            if event.idempotency_key:
                existing = conn.execute(
                    "SELECT * FROM events WHERE idempotency_key = ?",
                    (event.idempotency_key,),
                ).fetchone()
                if existing is not None:
                    return _row_to_event(existing)
            cursor = conn.execute(
                """
                INSERT INTO events (
                    interaction_id, occurred_at, source, capability, event_type,
                    stage, outcome, application, raw_text, processed_text,
                    summary, retention_until, error_category, metadata_json,
                    idempotency_key
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    event.interaction_id,
                    occurred_at,
                    event.source,
                    event.capability,
                    event.event_type,
                    event.stage,
                    event.outcome,
                    event.application,
                    event.raw_text,
                    event.processed_text,
                    event.summary,
                    event.retention_until,
                    event.error_category,
                    json.dumps(metadata),
                    event.idempotency_key,
                ),
            )
            row = conn.execute(
                "SELECT * FROM events WHERE id = ?",
                (int(cursor.lastrowid),),
            ).fetchone()
        if row is None:
            raise RuntimeError("Event insert succeeded but could not be reloaded")
        return _row_to_event(row)

    def get(self, event_id: int) -> InteractionEvent | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM events WHERE id = ?",
                (event_id,),
            ).fetchone()
        return _row_to_event(row) if row is not None else None

    def for_interaction(self, interaction_id: str) -> list[InteractionEvent]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM events WHERE interaction_id = ? ORDER BY id",
                (interaction_id,),
            ).fetchall()
        return [_row_to_event(row) for row in rows]

    def recent(self, *, limit: int = 20) -> list[InteractionEvent]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM events ORDER BY datetime(occurred_at) DESC, id DESC LIMIT ?",
                (limit,),
            ).fetchall()
        return [_row_to_event(row) for row in rows]


def _validate_event(event: NewInteractionEvent) -> None:
    required = {
        "interaction_id": event.interaction_id,
        "source": event.source,
        "capability": event.capability,
        "event_type": event.event_type,
        "stage": event.stage,
    }
    missing = [name for name, value in required.items() if not value.strip()]
    if missing:
        raise ValueError(f"Event fields cannot be empty: {', '.join(missing)}")
    if event.outcome not in VALID_OUTCOMES:
        raise ValueError(f"Invalid event outcome: {event.outcome}")


def _redact(value: Any, key: str = "") -> Any:
    normalized = key.lower()
    if any(part in normalized for part in _SENSITIVE_KEY_PARTS):
        return "[REDACTED]"
    if isinstance(value, dict):
        return {str(item_key): _redact(item_value, str(item_key)) for item_key, item_value in value.items()}
    if isinstance(value, list):
        return [_redact(item) for item in value]
    if isinstance(value, tuple):
        return [_redact(item) for item in value]
    return value


def _row_to_event(row: sqlite3.Row) -> InteractionEvent:
    return InteractionEvent(
        id=int(row["id"]),
        interaction_id=str(row["interaction_id"]),
        occurred_at=str(row["occurred_at"]),
        source=str(row["source"]),
        capability=str(row["capability"]),
        event_type=str(row["event_type"]),
        stage=str(row["stage"]),
        outcome=str(row["outcome"]),
        application=row["application"],
        raw_text=row["raw_text"],
        processed_text=row["processed_text"],
        summary=row["summary"],
        retention_until=row["retention_until"],
        error_category=row["error_category"],
        metadata_json=json.loads(row["metadata_json"] or "{}"),
        idempotency_key=row["idempotency_key"],
    )
