from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from src.events.models import (
    VALID_OUTCOMES,
    InteractionEvent,
    NewInteractionEvent,
)
from src.privacy import redact_sensitive_text, redact_sensitive_value


_DICTATION_METADATA_KEYS = {
    "content_policy",
    "fallback",
    "mode",
    "rewrite_fallback",
}


class EventStore:
    def __init__(
        self,
        db_path: str | Path,
        *,
        exact_retention_days: int = 7,
        excluded_applications: tuple[str, ...] = (),
    ) -> None:
        self.db_path = Path(db_path)
        self._exact_retention_days = exact_retention_days
        self._excluded_applications = tuple(value.casefold() for value in excluded_applications)
        if self.db_path.parent and str(self.db_path.parent) != ".":
            self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA secure_delete = ON")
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
                "CREATE INDEX IF NOT EXISTS idx_events_interaction ON events(interaction_id, id)"
            )
            conn.execute("CREATE INDEX IF NOT EXISTS idx_events_occurred_at ON events(occurred_at)")
            conn.execute(
                "CREATE UNIQUE INDEX IF NOT EXISTS idx_events_idempotency "
                "ON events(idempotency_key) WHERE idempotency_key IS NOT NULL"
            )
            self._migrate_dictation_retention(conn)
        self.purge_expired_content()

    def append(self, event: NewInteractionEvent) -> InteractionEvent:
        self.purge_expired_content()
        _validate_event(event)
        metadata = redact_sensitive_value(event.metadata_json or {})
        occurred_at = _normalize_timestamp(
            event.occurred_at or datetime.now(timezone.utc).isoformat()
        )
        if datetime.fromisoformat(occurred_at) > datetime.now(timezone.utc) + timedelta(minutes=5):
            raise ValueError("Event timestamps cannot be in the future")
        application = redact_sensitive_text(event.application)
        raw_text = redact_sensitive_text(event.raw_text)
        processed_text = redact_sensitive_text(event.processed_text)
        summary = redact_sensitive_text(event.summary)
        retention_until = (
            _normalize_timestamp(event.retention_until)
            if event.retention_until is not None
            else None
        )
        if event.capability == "dictation" and any((raw_text, processed_text, summary)):
            normalized_application = (application or "").casefold()
            excluded = not normalized_application or any(
                value in normalized_application for value in self._excluded_applications
            )
            if excluded or self._exact_retention_days == 0:
                raw_text = None
                processed_text = None
                summary = None
                retention_until = None
            else:
                policy_deadline = (
                    datetime.fromisoformat(occurred_at) + timedelta(days=self._exact_retention_days)
                ).isoformat()
                if retention_until is None or retention_until > policy_deadline:
                    retention_until = policy_deadline
        if event.capability == "dictation":
            metadata = {
                key: value for key, value in metadata.items() if key in _DICTATION_METADATA_KEYS
            }
        insert = "INSERT OR IGNORE" if event.idempotency_key else "INSERT"
        with self._connect() as conn:
            cursor = conn.execute(
                """
                %s INTO events (
                    interaction_id, occurred_at, source, capability, event_type,
                    stage, outcome, application, raw_text, processed_text,
                    summary, retention_until, error_category, metadata_json,
                    idempotency_key
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """
                % insert,
                (
                    event.interaction_id,
                    occurred_at,
                    event.source,
                    event.capability,
                    event.event_type,
                    event.stage,
                    event.outcome,
                    application,
                    raw_text,
                    processed_text,
                    summary,
                    retention_until,
                    event.error_category,
                    json.dumps(metadata),
                    event.idempotency_key,
                ),
            )
            if event.idempotency_key:
                row = conn.execute(
                    "SELECT * FROM events WHERE idempotency_key = ?",
                    (event.idempotency_key,),
                ).fetchone()
            else:
                row = conn.execute(
                    "SELECT * FROM events WHERE id = ?",
                    (int(cursor.lastrowid),),
                ).fetchone()
        if row is None:
            raise RuntimeError("Event insert succeeded but could not be reloaded")
        return _row_to_event(row)

    def get(self, event_id: int) -> InteractionEvent | None:
        self.purge_expired_content()
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM events WHERE id = ?",
                (event_id,),
            ).fetchone()
        return _row_to_event(row) if row is not None else None

    def for_interaction(self, interaction_id: str) -> list[InteractionEvent]:
        self.purge_expired_content()
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM events WHERE interaction_id = ? ORDER BY id",
                (interaction_id,),
            ).fetchall()
        return [_row_to_event(row) for row in rows]

    def recent(self, *, limit: int = 20) -> list[InteractionEvent]:
        self.purge_expired_content()
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM events ORDER BY datetime(occurred_at) DESC, id DESC LIMIT ?",
                (limit,),
            ).fetchall()
        return [_row_to_event(row) for row in rows]

    def unprojected_dictation_events(self) -> list[InteractionEvent]:
        self.purge_expired_content()
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT events.* FROM events
                LEFT JOIN entries ON entries.source_event_id = events.id
                WHERE events.capability = 'dictation'
                  AND events.stage = 'injection_reported_success'
                  AND events.outcome = 'succeeded'
                  AND entries.id IS NULL
                ORDER BY events.id
                """
            ).fetchall()
        return [_row_to_event(row) for row in rows]

    def purge_expired_content(self, *, now: str | None = None) -> int:
        cutoff = _normalize_timestamp(now or datetime.now(timezone.utc).isoformat())
        with self._connect() as conn:
            cursor = conn.execute(
                """
                UPDATE events
                SET raw_text = NULL, processed_text = NULL, summary = NULL
                WHERE retention_until IS NOT NULL
                  AND (
                    datetime(retention_until) <= datetime(?)
                    OR datetime(retention_until) IS NULL
                  )
                  AND (raw_text IS NOT NULL OR processed_text IS NOT NULL OR summary IS NOT NULL)
                """,
                (cutoff,),
            )
        return cursor.rowcount

    def _migrate_dictation_retention(self, conn: sqlite3.Connection) -> None:
        rows = conn.execute(
            """
            SELECT id, occurred_at, application, retention_until, metadata_json,
                   raw_text, processed_text, summary
            FROM events
            WHERE capability = 'dictation'
            """
        ).fetchall()
        for row in rows:
            safe_metadata = json.dumps(_safe_dictation_metadata(row["metadata_json"]))
            has_content = any(
                row[name] is not None for name in ("raw_text", "processed_text", "summary")
            )
            if not has_content:
                conn.execute(
                    "UPDATE events SET metadata_json = ? WHERE id = ?",
                    (safe_metadata, row["id"]),
                )
                continue
            application = str(row["application"] or "").casefold()
            excluded = not application or any(
                value in application for value in self._excluded_applications
            )
            if excluded or self._exact_retention_days == 0:
                conn.execute(
                    "UPDATE events SET raw_text = NULL, processed_text = NULL, summary = NULL, "
                    "metadata_json = ? "
                    "WHERE id = ?",
                    (safe_metadata, row["id"]),
                )
                continue
            try:
                occurred = datetime.fromisoformat(str(row["occurred_at"]))
                if occurred.tzinfo is None:
                    occurred = occurred.replace(tzinfo=timezone.utc)
                if occurred > datetime.now(timezone.utc) + timedelta(minutes=5):
                    raise ValueError("Future event timestamp")
                retention_until = (
                    (occurred + timedelta(days=self._exact_retention_days))
                    .astimezone(timezone.utc)
                    .isoformat()
                )
            except ValueError:
                retention_until = datetime.now(timezone.utc).isoformat()
            conn.execute(
                "UPDATE events SET retention_until = ?, metadata_json = ? WHERE id = ?",
                (
                    _earlier_timestamp(row["retention_until"], retention_until),
                    safe_metadata,
                    row["id"],
                ),
            )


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
        metadata_json=_load_metadata(row["metadata_json"]),
        idempotency_key=row["idempotency_key"],
    )


def _load_metadata(value: str | None) -> dict[str, Any]:
    try:
        loaded = json.loads(value or "{}")
    except (json.JSONDecodeError, TypeError, UnicodeDecodeError):
        return {}
    return loaded if isinstance(loaded, dict) else {}


def _normalize_timestamp(value: str) -> str:
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError as exc:
        raise ValueError("Event timestamps must be valid ISO-8601 values") from exc
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc).isoformat()


def _earlier_timestamp(current: str | None, policy_deadline: str) -> str:
    if current is None:
        return policy_deadline
    try:
        normalized = _normalize_timestamp(current)
    except ValueError:
        return datetime.now(timezone.utc).isoformat()
    return min(normalized, policy_deadline)


def _safe_dictation_metadata(value: str | None) -> dict[str, Any]:
    metadata = redact_sensitive_value(_load_metadata(value))
    return {key: item for key, item in metadata.items() if key in _DICTATION_METADATA_KEYS}
