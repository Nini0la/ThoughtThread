from __future__ import annotations

import logging
import threading
import uuid
from pathlib import Path
from typing import Protocol

from src.capabilities.dictation.routing import DictationRoute
from src.config import Settings
from src.events import EventProjector, EventStore, InteractionEvent, NewInteractionEvent


class Recorder(Protocol):
    @property
    def is_recording(self) -> bool: ...

    def start(self) -> None: ...

    def stop_and_save(self) -> Path: ...

    def cleanup_file(self, path: Path) -> None: ...


class Transcriber(Protocol):
    def transcribe_file(self, path: Path) -> str: ...


class Rewriter(Protocol):
    def rewrite(self, transcript: str, mode: str) -> str: ...


class Router(Protocol):
    def route(self) -> DictationRoute: ...


class Injector(Protocol):
    def inject_text(self, text: str) -> bool: ...


class DictationService:
    def __init__(
        self,
        settings: Settings,
        recorder: Recorder,
        transcriber: Transcriber,
        rewriter: Rewriter,
        router: Router,
        injector: Injector,
        event_store: EventStore,
        projector: EventProjector,
        logger: logging.Logger | None = None,
    ) -> None:
        self.settings = settings
        self.recorder = recorder
        self.transcriber = transcriber
        self.rewriter = rewriter
        self.router = router
        self.injector = injector
        self.event_store = event_store
        self.projector = projector
        self.logger = logger or logging.getLogger(__name__)
        self._interaction_id: str | None = None
        self._processing_lock = threading.Lock()
        self._active_worker: threading.Thread | None = None

    def on_hold_start(self) -> None:
        interaction_id = str(uuid.uuid4())
        try:
            self.recorder.start()
        except Exception as exc:  # noqa: BLE001 - external audio boundary
            self._append(
                interaction_id,
                stage="recording",
                outcome="failed",
                error_category=_error_category(exc),
            )
            self.logger.error("Failed to start recording: %s", exc)
            return
        self._interaction_id = interaction_id
        self._append(interaction_id, stage="recording", outcome="started")

    def on_hold_end(self) -> None:
        if self._active_worker and self._active_worker.is_alive():
            self._drop_overlapping_recording()
            return
        worker = threading.Thread(target=self.process_current_recording, daemon=True)
        self._active_worker = worker
        worker.start()

    def process_current_recording(self) -> None:
        with self._processing_lock:
            interaction_id = self._interaction_id or str(uuid.uuid4())
            self._interaction_id = None
            path: Path | None = None
            route: DictationRoute | None = None
            transcript: str | None = None
            final_text: str | None = None
            rewrite_fallback = False
            try:
                path = self.recorder.stop_and_save()
                self._append(
                    interaction_id,
                    stage="audio_captured",
                    outcome="succeeded",
                )
                transcript = self.transcriber.transcribe_file(path)
                self._append(
                    interaction_id,
                    stage="transcribed",
                    outcome="succeeded",
                    raw_text=transcript,
                )
                route = self.router.route()
                final_text = transcript
                if self.settings.enable_polishing:
                    try:
                        final_text = self.rewriter.rewrite(transcript, route.mode)
                        self._append(
                            interaction_id,
                            stage="rewritten",
                            outcome="succeeded",
                            application=route.application,
                            raw_text=transcript,
                            processed_text=final_text,
                            metadata_json={"mode": route.mode},
                        )
                    except Exception as exc:  # noqa: BLE001 - raw fallback is intentional
                        rewrite_fallback = True
                        self._append(
                            interaction_id,
                            stage="rewritten",
                            outcome="failed",
                            application=route.application,
                            raw_text=transcript,
                            error_category=_error_category(exc),
                            metadata_json={"mode": route.mode, "fallback": "raw"},
                        )
                inserted = self.injector.inject_text(final_text)
                if not inserted:
                    raise RuntimeError("Text injection received empty text")
                final_event = self._append(
                    interaction_id,
                    stage="injection_reported_success",
                    outcome="succeeded",
                    application=route.application,
                    raw_text=transcript,
                    processed_text=final_text,
                    summary=_activity_summary(route.application, final_text),
                    metadata_json={
                        "mode": route.mode,
                        "rewrite_fallback": rewrite_fallback,
                    },
                    idempotency_key=f"{interaction_id}:injected",
                )
                if final_event is not None:
                    self._project(final_event)
            except Exception as exc:  # noqa: BLE001 - workflow boundary
                stage = _failure_stage(path, transcript, final_text)
                self._append(
                    interaction_id,
                    stage=stage,
                    outcome="failed",
                    application=route.application if route else None,
                    raw_text=transcript,
                    processed_text=final_text,
                    error_category=_error_category(exc),
                )
                self.logger.error("Dictation failed during %s: %s", stage, exc)
            finally:
                if path is not None:
                    self.recorder.cleanup_file(path)

    def _drop_overlapping_recording(self) -> None:
        interaction_id = self._interaction_id or str(uuid.uuid4())
        try:
            if self.recorder.is_recording:
                path = self.recorder.stop_and_save()
                self.recorder.cleanup_file(path)
        except Exception:  # noqa: BLE001 - best-effort cleanup
            pass
        self._interaction_id = None
        self._append(
            interaction_id,
            stage="overlapping_capture",
            outcome="cancelled",
        )

    def _append(
        self,
        interaction_id: str,
        *,
        stage: str,
        outcome: str,
        application: str | None = None,
        raw_text: str | None = None,
        processed_text: str | None = None,
        summary: str | None = None,
        error_category: str | None = None,
        metadata_json: dict | None = None,
        idempotency_key: str | None = None,
    ) -> InteractionEvent | None:
        try:
            return self.event_store.append(
                NewInteractionEvent(
                    interaction_id=interaction_id,
                    source="push_to_talk",
                    capability="dictation",
                    event_type="dictation_action",
                    stage=stage,
                    outcome=outcome,
                    application=application,
                    raw_text=raw_text,
                    processed_text=processed_text,
                    summary=summary,
                    error_category=error_category,
                    metadata_json=metadata_json,
                    idempotency_key=idempotency_key,
                )
            )
        except Exception as exc:  # noqa: BLE001 - memory cannot block dictation
            self.logger.error("Could not record dictation event: %s", exc)
            return None

    def _project(self, event: InteractionEvent) -> None:
        try:
            self.projector.project_dictation(event)
        except Exception as exc:  # noqa: BLE001 - enrichment cannot block insertion
            self.logger.error("Could not project dictation memory: %s", exc)


def _activity_summary(application: str | None, text: str) -> str:
    normalized = " ".join(text.split())
    if len(normalized) > 180:
        normalized = normalized[:177].rstrip() + "..."
    target = application or "the active application"
    return f"Dictated in {target}: {normalized}"


def _failure_stage(
    path: Path | None,
    transcript: str | None,
    final_text: str | None,
) -> str:
    if path is None:
        return "audio_capture"
    if transcript is None:
        return "transcription"
    if final_text is None:
        return "rewriting"
    return "injection"


def _error_category(error: Exception) -> str:
    return type(error).__name__
