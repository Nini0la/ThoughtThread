from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import TYPE_CHECKING

from src.events.models import InteractionEvent
from src.memory_store import MemoryEntry, MemoryStore, NewMemoryEntry

if TYPE_CHECKING:
    from src.events.store import EventStore


class EventProjector:
    def __init__(
        self,
        memory_store: MemoryStore,
        *,
        summary_retention_days: int = 30,
    ) -> None:
        self._memory_store = memory_store
        self._summary_retention_days = summary_retention_days

    def project_dictation(self, event: InteractionEvent) -> MemoryEntry | None:
        if (
            event.capability != "dictation"
            or event.stage != "injection_reported_success"
            or event.outcome != "succeeded"
        ):
            return None
        existing = self._memory_store.get_entry_by_source_event_id(event.id)
        if existing is not None:
            return existing

        try:
            retention_until = _retention_until(
                event.occurred_at,
                self._summary_retention_days,
            )
        except ValueError:
            return None
        if retention_until <= datetime.now(timezone.utc).isoformat():
            return None
        summary = _dictation_summary(event)
        metadata = {
            "projection": "dictation-v1",
            "interaction_id": event.interaction_id,
            "application": event.application,
            "action_stage": event.stage,
        }
        return self._memory_store.add_entry(
            NewMemoryEntry(
                raw_transcript=summary,
                cleaned_text=summary,
                entry_type="CONTEXT",
                source_event_id=event.id,
                metadata_json=metadata,
                retention_until=retention_until,
            )
        )

    def reprocess_pending(self, event_store: EventStore) -> int:
        projected = 0
        for event in event_store.unprojected_dictation_events():
            try:
                if self.project_dictation(event) is not None:
                    projected += 1
            except Exception:  # noqa: BLE001 - one malformed event must not block later work
                continue
        return projected

    def purge_expired(self) -> int:
        return self._memory_store.purge_expired()


def _dictation_summary(event: InteractionEvent) -> str:
    application = event.application or "the active application"
    return f"Used dictation in {application}."


def _retention_until(occurred_at: str, days: int) -> str:
    occurred = datetime.fromisoformat(occurred_at)
    if occurred.tzinfo is None:
        occurred = occurred.replace(tzinfo=timezone.utc)
    return (occurred + timedelta(days=days)).astimezone(timezone.utc).isoformat()
