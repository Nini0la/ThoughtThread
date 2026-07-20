from __future__ import annotations

from src.events.models import InteractionEvent
from src.memory_store import MemoryEntry, MemoryStore, NewMemoryEntry


class EventProjector:
    def __init__(self, memory_store: MemoryStore) -> None:
        self._memory_store = memory_store

    def project_dictation(self, event: InteractionEvent) -> MemoryEntry | None:
        if event.capability != "dictation" or event.outcome != "succeeded":
            return None
        existing = self._memory_store.get_entry_by_source_event_id(event.id)
        if existing is not None:
            return existing

        summary = event.summary or _dictation_summary(event)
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
            )
        )


def _dictation_summary(event: InteractionEvent) -> str:
    application = event.application or "the active application"
    content = event.processed_text or event.raw_text
    if content:
        return f"Dictated in {application}: {content}"
    return f"Used dictation in {application}."
