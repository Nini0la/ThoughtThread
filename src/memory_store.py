from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterable

from src.privacy import redact_sensitive_text, redact_sensitive_value


VALID_STATUSES = {"open", "done", "archived"}


@dataclass(frozen=True)
class MemoryEntry:
    id: int
    created_at: str
    raw_transcript: str
    cleaned_text: str
    entry_type: str
    status: str
    due_at: str | None
    tags: list[str]
    metadata_json: dict[str, Any]
    source_event_id: int | None
    retention_until: str | None


@dataclass(frozen=True)
class NewMemoryEntry:
    raw_transcript: str
    cleaned_text: str
    entry_type: str
    status: str = "open"
    due_at: str | None = None
    tags: list[str] | None = None
    metadata_json: dict[str, Any] | None = None
    source_event_id: int | None = None
    retention_until: str | None = None


class MemoryStore:
    def __init__(
        self,
        db_path: str | Path,
        *,
        dictation_summary_retention_days: int = 30,
    ) -> None:
        self.db_path = Path(db_path)
        self._dictation_summary_retention_days = dictation_summary_retention_days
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
                CREATE TABLE IF NOT EXISTS entries (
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
            conn.execute("CREATE INDEX IF NOT EXISTS idx_entries_created_at ON entries(created_at)")
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_entries_type_status ON entries(entry_type, status)"
            )
            columns = {
                str(row["name"]) for row in conn.execute("PRAGMA table_info(entries)").fetchall()
            }
            if "source_event_id" not in columns:
                conn.execute("ALTER TABLE entries ADD COLUMN source_event_id INTEGER")
            if "retention_until" not in columns:
                conn.execute("ALTER TABLE entries ADD COLUMN retention_until TEXT")
            conn.execute(
                "CREATE UNIQUE INDEX IF NOT EXISTS idx_entries_source_event "
                "ON entries(source_event_id) WHERE source_event_id IS NOT NULL"
            )
            self._migrate_dictation_projections(conn)
        self.purge_expired()

    def add_entry(self, entry: NewMemoryEntry) -> MemoryEntry:
        self.purge_expired()
        if entry.status not in VALID_STATUSES:
            raise ValueError(f"Invalid status: {entry.status}")
        created_at = datetime.now(timezone.utc).isoformat()
        tags = entry.tags or []
        metadata = entry.metadata_json or {}
        raw_transcript = redact_sensitive_text(entry.raw_transcript)
        cleaned_text = redact_sensitive_text(entry.cleaned_text)
        retention_until = (
            _normalize_timestamp(entry.retention_until)
            if entry.retention_until is not None
            else None
        )
        if metadata.get("projection") == "dictation-v1":
            application = metadata.get("application") or "the active application"
            raw_transcript = f"Used dictation in {application}."
            cleaned_text = raw_transcript
            policy_deadline = (
                datetime.fromisoformat(created_at)
                + timedelta(days=self._dictation_summary_retention_days)
            ).isoformat()
            if retention_until is None or retention_until > policy_deadline:
                retention_until = policy_deadline
        with self._connect() as conn:
            insert = "INSERT OR IGNORE" if entry.source_event_id is not None else "INSERT"
            cursor = conn.execute(
                """
                %s INTO entries (
                    created_at, raw_transcript, cleaned_text, entry_type,
                    status, due_at, tags, metadata_json, source_event_id,
                    retention_until
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """
                % insert,
                (
                    created_at,
                    raw_transcript,
                    cleaned_text,
                    entry.entry_type,
                    entry.status,
                    redact_sensitive_text(entry.due_at),
                    json.dumps(redact_sensitive_value(tags)),
                    json.dumps(redact_sensitive_value(metadata)),
                    entry.source_event_id,
                    retention_until,
                ),
            )
            if cursor.rowcount == 0 and entry.source_event_id is not None:
                row = conn.execute(
                    "SELECT * FROM entries WHERE source_event_id = ?",
                    (entry.source_event_id,),
                ).fetchone()
                if row is None:
                    raise RuntimeError("Entry insert was ignored without an existing projection")
                return _row_to_entry(row)
            row_id = int(cursor.lastrowid)
            row = conn.execute("SELECT * FROM entries WHERE id = ?", (row_id,)).fetchone()
        stored = _row_to_entry(row) if row is not None else None
        if stored is None:
            raise RuntimeError("Entry insert succeeded but could not be reloaded")
        return stored

    def get_entry(self, entry_id: int) -> MemoryEntry | None:
        self.purge_expired()
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM entries WHERE id = ?", (entry_id,)).fetchone()
        return _row_to_entry(row) if row else None

    def get_entry_by_source_event_id(self, event_id: int) -> MemoryEntry | None:
        self.purge_expired()
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM entries WHERE source_event_id = ?",
                (event_id,),
            ).fetchone()
        return _row_to_entry(row) if row else None

    def recent_entries(
        self,
        *,
        limit: int = 10,
        entry_types: Iterable[str] | None = None,
        statuses: Iterable[str] | None = None,
    ) -> list[MemoryEntry]:
        self.purge_expired()
        clauses: list[str] = []
        params: list[str | int] = []
        if entry_types:
            values = list(entry_types)
            clauses.append(f"entry_type IN ({','.join('?' for _ in values)})")
            params.extend(values)
        if statuses:
            values = list(statuses)
            clauses.append(f"status IN ({','.join('?' for _ in values)})")
            params.extend(values)

        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        params.append(limit)
        with self._connect() as conn:
            rows = conn.execute(
                f"SELECT * FROM entries {where} ORDER BY datetime(created_at) DESC, id DESC LIMIT ?",
                params,
            ).fetchall()
        return [_row_to_entry(row) for row in rows]

    def search_entries(
        self,
        keyword: str,
        *,
        limit: int = 10,
        statuses: Iterable[str] | None = None,
    ) -> list[MemoryEntry]:
        self.purge_expired()
        keyword = keyword.strip().lower()
        if not keyword:
            return []
        clauses = ["lower(cleaned_text) LIKE ?"]
        params: list[str | int] = [f"%{keyword}%"]
        if statuses:
            values = list(statuses)
            clauses.append(f"status IN ({','.join('?' for _ in values)})")
            params.extend(values)
        params.append(limit)
        with self._connect() as conn:
            rows = conn.execute(
                f"""
                SELECT * FROM entries
                WHERE {" AND ".join(clauses)}
                ORDER BY datetime(created_at) DESC, id DESC
                LIMIT ?
                """,
                params,
            ).fetchall()
        return [_row_to_entry(row) for row in rows]

    def mark_last_task_done(self) -> MemoryEntry | None:
        self.purge_expired()
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT * FROM entries
                WHERE entry_type = 'TASK' AND status = 'open'
                ORDER BY datetime(created_at) DESC, id DESC
                LIMIT 1
                """
            ).fetchone()
            if row is None:
                return None
            conn.execute("UPDATE entries SET status = 'done' WHERE id = ?", (row["id"],))
            updated = conn.execute("SELECT * FROM entries WHERE id = ?", (row["id"],)).fetchone()
        return _row_to_entry(updated) if updated else None

    def purge_expired(self, *, now: str | None = None) -> int:
        cutoff = _normalize_timestamp(now or datetime.now(timezone.utc).isoformat())
        with self._connect() as conn:
            cursor = conn.execute(
                """
                DELETE FROM entries
                WHERE retention_until IS NOT NULL
                  AND (
                    datetime(retention_until) <= datetime(?)
                    OR datetime(retention_until) IS NULL
                  )
                """,
                (cutoff,),
            )
        return cursor.rowcount

    def _migrate_dictation_projections(self, conn: sqlite3.Connection) -> None:
        events_exist = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'events'"
        ).fetchone()
        if events_exist:
            rows = conn.execute(
                """
                SELECT entries.id, entries.created_at, entries.metadata_json,
                       entries.retention_until, events.capability AS event_capability,
                       events.application AS event_application
                FROM entries
                LEFT JOIN events ON events.id = entries.source_event_id
                WHERE entries.source_event_id IS NOT NULL
                """
            ).fetchall()
        else:
            rows = conn.execute(
                """
                SELECT id, created_at, metadata_json, retention_until,
                       NULL AS event_capability, NULL AS event_application
                FROM entries
                WHERE source_event_id IS NOT NULL
                """
            ).fetchall()
        for row in rows:
            metadata = _load_json(row["metadata_json"], {}, dict)
            if (
                metadata.get("projection") != "dictation-v1"
                and row["event_capability"] != "dictation"
            ):
                continue
            application = (
                metadata.get("application") or row["event_application"] or "the active application"
            )
            application = str(application).split(" | ", maxsplit=1)[0]
            summary = f"Used dictation in {application}."
            try:
                created = datetime.fromisoformat(str(row["created_at"]))
                if created.tzinfo is None:
                    created = created.replace(tzinfo=timezone.utc)
                retention_until = (
                    (created + timedelta(days=self._dictation_summary_retention_days))
                    .astimezone(timezone.utc)
                    .isoformat()
                )
            except ValueError:
                retention_until = datetime.now(timezone.utc).isoformat()
            conn.execute(
                """
                UPDATE entries
                SET raw_transcript = ?, cleaned_text = ?, retention_until = ?
                WHERE id = ?
                """,
                (
                    summary,
                    summary,
                    _earlier_timestamp(row["retention_until"], retention_until),
                    row["id"],
                ),
            )


def _row_to_entry(row: sqlite3.Row) -> MemoryEntry:
    return MemoryEntry(
        id=int(row["id"]),
        created_at=str(row["created_at"]),
        raw_transcript=str(row["raw_transcript"]),
        cleaned_text=str(row["cleaned_text"]),
        entry_type=str(row["entry_type"]),
        status=str(row["status"]),
        due_at=row["due_at"],
        tags=_load_json(row["tags"], [], list),
        metadata_json=_load_json(row["metadata_json"], {}, dict),
        source_event_id=(
            int(row["source_event_id"]) if row["source_event_id"] is not None else None
        ),
        retention_until=row["retention_until"],
    )


def _load_json(value: str | None, default: Any, expected_type: type) -> Any:
    try:
        loaded = json.loads(value or json.dumps(default))
    except (json.JSONDecodeError, TypeError, UnicodeDecodeError):
        return default
    return loaded if isinstance(loaded, expected_type) else default


def _normalize_timestamp(value: str) -> str:
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError as exc:
        raise ValueError("Memory retention timestamps must be valid ISO-8601 values") from exc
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
