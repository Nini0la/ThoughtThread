from __future__ import annotations

import logging
import threading
import uuid
from collections.abc import Iterator
from contextlib import AbstractContextManager, contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Callable, Protocol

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
    def inject_text(
        self,
        text: str,
        *,
        paste_guard: Callable[[], AbstractContextManager[None]] | None = None,
    ) -> bool: ...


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
        self._injection_lock = threading.Lock()
        self._state_lock = threading.Condition()
        self._active_worker: threading.Thread | None = None
        self._processing = False
        self._starting = False
        self._release_requested = False
        self._closed = False
        self._shutdown_requested = threading.Event()

    def on_hold_start(self) -> None:
        interaction_id = str(uuid.uuid4())
        with self._state_lock:
            busy = bool(
                self._closed
                or self._interaction_id
                or self._starting
                or self._processing
                or (self._active_worker and self._active_worker.is_alive())
                or self.recorder.is_recording
            )
            if not busy:
                self._interaction_id = interaction_id
                self._starting = True
                self._release_requested = False
        if busy:
            self._append(
                interaction_id,
                stage="overlapping_capture",
                outcome="cancelled",
            )
            return
        try:
            self.recorder.start()
        except Exception as exc:  # noqa: BLE001 - external audio boundary
            with self._state_lock:
                if self._interaction_id == interaction_id:
                    self._interaction_id = None
                self._starting = False
                self._state_lock.notify_all()
            self._append(
                interaction_id,
                stage="recording",
                outcome="failed",
                error_category=_error_category(exc),
            )
            self.logger.error("Failed to start recording (%s).", _error_category(exc))
            return
        with self._state_lock:
            release_requested = self._release_requested
            closed = self._closed
            if not closed:
                self._starting = False
                self._state_lock.notify_all()
        if closed:
            self._cancel_capture(interaction_id, stage="shutdown_capture")
            with self._state_lock:
                if self._interaction_id == interaction_id:
                    self._interaction_id = None
                self._starting = False
                self._state_lock.notify_all()
            return
        if release_requested:
            self.on_hold_end()
        self._append(interaction_id, stage="recording", outcome="started")

    def on_hold_end(self) -> None:
        with self._state_lock:
            if self._starting:
                self._release_requested = True
                return
            if self._closed:
                return
            if self._interaction_id is None:
                return
            if self._active_worker and self._active_worker.is_alive():
                return
            interaction_id = self._interaction_id
            self._interaction_id = None
            self._processing = True
            worker = threading.Thread(
                target=self.process_current_recording,
                args=(interaction_id,),
                daemon=False,
            )
            self._active_worker = worker
            worker.start()

    def process_current_recording(self, interaction_id: str | None = None) -> None:
        with self._processing_lock:
            with self._state_lock:
                interaction_id = interaction_id or self._interaction_id or str(uuid.uuid4())
                if self._interaction_id == interaction_id:
                    self._interaction_id = None
                self._processing = True
            path: Path | None = None
            route: DictationRoute | None = None
            transcript: str | None = None
            final_text: str | None = None
            rewrite_fallback = False
            retain_exact_content = False
            exact_retention_until: str | None = None
            stage = "audio_capture"
            try:
                path = self.recorder.stop_and_save()
                self._append(
                    interaction_id,
                    stage="audio_captured",
                    outcome="succeeded",
                )
                self._ensure_running()
                stage = "routing"
                route = self.router.route()
                if not route.application:
                    raise FocusedApplicationChangedError(
                        "The focused application could not be verified."
                    )
                retain_exact_content = bool(
                    self.settings.dictation_exact_retention_days
                    and not self.settings.excludes_dictation_content(route.application)
                )
                if retain_exact_content:
                    exact_retention_until = _retention_until(
                        self.settings.dictation_exact_retention_days
                    )
                content_policy = (
                    f"exact_{self.settings.dictation_exact_retention_days}_days"
                    if retain_exact_content
                    else "metadata_only"
                )
                stage = "transcription"
                transcript = self.transcriber.transcribe_file(path)
                self._ensure_running()
                self._append(
                    interaction_id,
                    stage="transcribed",
                    outcome="succeeded",
                    application=route.application,
                    raw_text=transcript if retain_exact_content else None,
                    retention_until=exact_retention_until,
                    metadata_json={"content_policy": content_policy},
                )
                final_text = transcript
                if self.settings.enable_polishing:
                    stage = "rewriting"
                    try:
                        final_text = self.rewriter.rewrite(transcript, route.mode)
                        self._ensure_running()
                        self._append(
                            interaction_id,
                            stage="rewritten",
                            outcome="succeeded",
                            application=route.application,
                            raw_text=transcript if retain_exact_content else None,
                            processed_text=final_text if retain_exact_content else None,
                            retention_until=exact_retention_until,
                            metadata_json={
                                "mode": route.mode,
                                "content_policy": content_policy,
                            },
                        )
                    except Exception as exc:  # noqa: BLE001 - raw fallback is intentional
                        rewrite_fallback = True
                        self._append(
                            interaction_id,
                            stage="rewritten",
                            outcome="failed",
                            application=route.application,
                            raw_text=transcript if retain_exact_content else None,
                            retention_until=exact_retention_until,
                            error_category=_error_category(exc),
                            metadata_json={
                                "mode": route.mode,
                                "fallback": "raw",
                                "content_policy": content_policy,
                            },
                        )
                stage = "injection"
                inserted = self.injector.inject_text(
                    final_text,
                    paste_guard=lambda: self._injection_guard(route),
                )
                if not inserted:
                    raise RuntimeError("Text injection received empty text")
                self._ensure_running()
                final_event = self._append(
                    interaction_id,
                    stage="injection_reported_success",
                    outcome="succeeded",
                    application=route.application,
                    raw_text=transcript if retain_exact_content else None,
                    processed_text=final_text if retain_exact_content else None,
                    summary=(
                        _activity_summary(route.application) if retain_exact_content else None
                    ),
                    retention_until=exact_retention_until,
                    metadata_json={
                        "mode": route.mode,
                        "rewrite_fallback": rewrite_fallback,
                        "content_policy": content_policy,
                    },
                    idempotency_key=f"{interaction_id}:injected",
                )
                if final_event is not None:
                    self._project(final_event)
            except Exception as exc:  # noqa: BLE001 - workflow boundary
                outcome = "cancelled" if isinstance(exc, DictationShutdownError) else "failed"
                self._append(
                    interaction_id,
                    stage=stage,
                    outcome=outcome,
                    application=route.application if route else None,
                    raw_text=transcript if retain_exact_content else None,
                    processed_text=final_text if retain_exact_content else None,
                    retention_until=exact_retention_until,
                    error_category=_error_category(exc),
                )
                self.logger.error(
                    "Dictation failed during %s (%s).",
                    stage,
                    _error_category(exc),
                )
            finally:
                cleanup_error: Exception | None = None
                if path is not None:
                    try:
                        self.recorder.cleanup_file(path)
                    except Exception as exc:  # noqa: BLE001 - record cleanup failure safely
                        cleanup_error = exc
                with self._state_lock:
                    self._processing = False
                    self._active_worker = None
                    self._state_lock.notify_all()
                if cleanup_error is not None:
                    self._append(
                        interaction_id,
                        stage="audio_cleanup",
                        outcome="failed",
                        error_category=_error_category(cleanup_error),
                    )
                    self.logger.error(
                        "Temporary audio cleanup failed (%s).",
                        _error_category(cleanup_error),
                    )

    def shutdown(self) -> None:
        with self._injection_lock:
            self._shutdown_requested.set()
        with self._state_lock:
            self._closed = True
            if self._starting:
                self._release_requested = True
                self._state_lock.wait_for(
                    lambda: not self._starting,
                    timeout=5,
                )
            interaction_id = self._interaction_id
            worker = self._active_worker
            should_cancel_capture = (
                interaction_id is not None and not self._processing and not self._starting
            )
            if should_cancel_capture:
                self._interaction_id = None
        for boundary in (self.transcriber, self.rewriter):
            cancel = getattr(boundary, "cancel", None)
            if cancel is not None:
                cancel()
        if should_cancel_capture:
            self._cancel_capture(
                interaction_id or str(uuid.uuid4()),
                stage="shutdown_capture",
            )
        if worker is not None and worker.is_alive() and worker is not threading.current_thread():
            worker.join(timeout=self.settings.azure_request_timeout_seconds + 5)
            if worker.is_alive():
                self.logger.warning("Dictation cleanup is still finishing after shutdown.")

    def _cancel_capture(self, interaction_id: str, *, stage: str) -> None:
        path: Path | None = None
        error: Exception | None = None
        try:
            path = self.recorder.stop_and_save()
        except Exception as exc:  # noqa: BLE001 - best-effort shutdown
            error = exc
        finally:
            if path is not None:
                try:
                    self.recorder.cleanup_file(path)
                except Exception as exc:  # noqa: BLE001 - report cleanup failure safely
                    error = exc
        self._append(
            interaction_id,
            stage=stage,
            outcome="cancelled",
            error_category=_error_category(error) if error else None,
        )

    def _ensure_running(self) -> None:
        if self._shutdown_requested.is_set():
            raise DictationShutdownError("Dictation was cancelled during shutdown.")

    @contextmanager
    def _injection_guard(self, expected: DictationRoute) -> Iterator[None]:
        current = self.router.route()
        with self._injection_lock:
            self._ensure_running()
            expected_focus = expected.focus_id or _normalized_application(expected.application)
            current_focus = current.focus_id or _normalized_application(current.application)
            if not current.application or current_focus != expected_focus:
                raise FocusedApplicationChangedError(
                    "Focused application changed before text insertion."
                )
            yield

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
        retention_until: str | None = None,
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
                    retention_until=retention_until,
                    error_category=error_category,
                    metadata_json=metadata_json,
                    idempotency_key=idempotency_key,
                )
            )
        except Exception as exc:  # noqa: BLE001 - memory cannot block dictation
            self.logger.error(
                "Could not record dictation event (%s).",
                _error_category(exc),
            )
            return None

    def _project(self, event: InteractionEvent) -> None:
        try:
            self.projector.project_dictation(event)
        except Exception as exc:  # noqa: BLE001 - enrichment cannot block insertion
            self.logger.error(
                "Could not project dictation memory (%s).",
                _error_category(exc),
            )


class FocusedApplicationChangedError(RuntimeError):
    pass


class DictationShutdownError(RuntimeError):
    pass


def _activity_summary(application: str | None) -> str:
    target = application or "the active application"
    return f"Used dictation in {target}."


def _error_category(error: Exception | None) -> str:
    if error is None:
        return "unknown_error"
    return type(error).__name__


def _retention_until(days: int) -> str:
    return (datetime.now(timezone.utc) + timedelta(days=days)).isoformat()


def _normalized_application(application: str | None) -> str:
    return (application or "").strip().casefold()
