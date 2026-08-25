from __future__ import annotations

import logging
import threading
from typing import Protocol


class ExpiredEventPurger(Protocol):
    def purge_expired_content(self) -> int: ...


class ExpiredMemoryPurger(Protocol):
    def purge_expired(self) -> int: ...


class RetentionService:
    def __init__(
        self,
        event_store: ExpiredEventPurger,
        memory_store: ExpiredMemoryPurger,
        *,
        interval_seconds: float = 60.0,
        logger: logging.Logger | None = None,
    ) -> None:
        self._event_store = event_store
        self._memory_store = memory_store
        self._interval_seconds = min(interval_seconds, 60.0)
        self._logger = logger or logging.getLogger(__name__)
        self._stop_requested = threading.Event()
        self._worker: threading.Thread | None = None

    def start(self) -> None:
        if self._worker and self._worker.is_alive():
            return
        self._stop_requested.clear()
        self._worker = threading.Thread(target=self._run, daemon=True)
        self._worker.start()

    def stop(self) -> None:
        self._stop_requested.set()
        if self._worker and self._worker.is_alive():
            self._worker.join(timeout=1)
        self._worker = None

    def _run(self) -> None:
        while not self._stop_requested.is_set():
            try:
                self._event_store.purge_expired_content()
                self._memory_store.purge_expired()
            except Exception as exc:  # noqa: BLE001 - cleanup must not stop the listener
                self._logger.error(
                    "Retention cleanup failed (%s).",
                    type(exc).__name__,
                )
            if self._stop_requested.wait(self._interval_seconds):
                return
