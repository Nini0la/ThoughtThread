from __future__ import annotations

from dataclasses import dataclass
from typing import Any


VALID_OUTCOMES = {"started", "succeeded", "failed", "cancelled"}


@dataclass(frozen=True)
class InteractionEvent:
    id: int
    interaction_id: str
    occurred_at: str
    source: str
    capability: str
    event_type: str
    stage: str
    outcome: str
    application: str | None
    raw_text: str | None
    processed_text: str | None
    summary: str | None
    retention_until: str | None
    error_category: str | None
    metadata_json: dict[str, Any]
    idempotency_key: str | None


@dataclass(frozen=True)
class NewInteractionEvent:
    interaction_id: str
    source: str
    capability: str
    event_type: str
    stage: str
    outcome: str
    application: str | None = None
    raw_text: str | None = None
    processed_text: str | None = None
    summary: str | None = None
    retention_until: str | None = None
    error_category: str | None = None
    metadata_json: dict[str, Any] | None = None
    idempotency_key: str | None = None
    occurred_at: str | None = None
