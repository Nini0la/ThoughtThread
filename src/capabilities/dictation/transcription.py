from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable
from pathlib import Path

from azure.identity import DefaultAzureCredential, get_bearer_token_provider
from openai import (
    APIConnectionError,
    APIStatusError,
    APITimeoutError,
    AzureOpenAI,
    RateLimitError,
)

from src.config import Settings


class TranscriptionService:
    def __init__(
        self,
        settings: Settings,
        logger: logging.Logger | None = None,
        client: AzureOpenAI | None = None,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self.settings = settings
        self.logger = logger or logging.getLogger(__name__)
        self.client = client or self._build_client()
        self._sleep = sleep
        self._cancelled = threading.Event()

    def cancel(self) -> None:
        self._cancelled.set()

    def transcribe_file(self, path: Path) -> str:
        last_error: Exception | None = None
        for attempt in range(1, self.settings.retry_attempts + 1):
            if self._cancelled.is_set():
                raise RuntimeError("Transcription was cancelled.")
            try:
                with path.open("rb") as audio_file:
                    response = self.client.audio.transcriptions.create(
                        file=audio_file,
                        model=self.settings.whisper_deployment_name,
                    )
                text = (response.text or "").strip()
                if not text:
                    raise RuntimeError("Transcription response was empty.")
                return text
            except (
                APIConnectionError,
                APIStatusError,
                APITimeoutError,
                RateLimitError,
                RuntimeError,
            ) as exc:
                last_error = exc
                if self._cancelled.is_set():
                    raise RuntimeError("Transcription was cancelled.") from None
                if attempt < self.settings.retry_attempts:
                    self._sleep(self.settings.retry_backoff_seconds * attempt)
        assert last_error is not None
        raise RuntimeError(
            f"Transcription failed after {self.settings.retry_attempts} attempts."
        ) from None

    def _build_client(self) -> AzureOpenAI:
        if not self.settings.azure_openai_endpoint:
            raise RuntimeError("AZURE_OPENAI_ENDPOINT is required for transcription")
        if self.settings.use_azure_ad_auth:
            token_provider = get_bearer_token_provider(
                DefaultAzureCredential(),
                "https://cognitiveservices.azure.com/.default",
            )
            return AzureOpenAI(
                azure_endpoint=self.settings.azure_openai_endpoint,
                api_version=self.settings.azure_openai_api_version,
                azure_ad_token_provider=token_provider,
                timeout=self.settings.azure_request_timeout_seconds,
            )
        return AzureOpenAI(
            azure_endpoint=self.settings.azure_openai_endpoint,
            api_key=self.settings.azure_openai_api_key,
            api_version=self.settings.azure_openai_api_version,
            timeout=self.settings.azure_request_timeout_seconds,
        )
