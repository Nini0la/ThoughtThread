from __future__ import annotations

import time
import threading
from collections.abc import Callable

from azure.identity import DefaultAzureCredential, get_bearer_token_provider
from openai import (
    APIConnectionError,
    APIStatusError,
    APITimeoutError,
    AzureOpenAI,
    RateLimitError,
)

from src.config import Settings


REWRITE_MODE_PROMPTS = {
    "clean_prose": (
        "Rewrite the text into clean prose with corrected grammar and punctuation. "
        "Remove filler words and stutters while preserving intent and tone."
    ),
    "casual_chat": (
        "Rewrite for an informal chat message. Keep it concise and natural. "
        "Remove filler words and preserve the original meaning."
    ),
    "email": (
        "Rewrite as a professional email message. Keep tone polite and direct. "
        "Do not invent facts. Remove filler words and obvious speech disfluencies."
    ),
    "technical": (
        "Rewrite for technical clarity. Preserve terminology, precision, and meaning. "
        "Fix grammar and remove filler words without over-editing."
    ),
    "raw_transcript": (
        "Return the transcript with minimal edits only: fix obvious punctuation and "
        "casing, do not rephrase content."
    ),
}


class RewriteService:
    def __init__(
        self,
        settings: Settings,
        *,
        client: AzureOpenAI | None = None,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self.settings = settings
        self.client = client or self._build_client()
        self._sleep = sleep
        self._cancelled = threading.Event()

    def cancel(self) -> None:
        self._cancelled.set()

    def rewrite(self, transcript: str, mode: str) -> str:
        if mode == "raw_transcript":
            return transcript
        prompt = REWRITE_MODE_PROMPTS.get(
            mode,
            REWRITE_MODE_PROMPTS["clean_prose"],
        )
        last_error: Exception | None = None
        for attempt in range(1, self.settings.retry_attempts + 1):
            if self._cancelled.is_set():
                raise RuntimeError("Rewrite was cancelled.")
            try:
                completion = self.client.chat.completions.create(
                    model=self.settings.gpt_deployment_name,
                    temperature=0.2,
                    messages=[
                        {
                            "role": "system",
                            "content": (
                                "You are a dictation assistant. Improve readability "
                                "while preserving meaning, voice, and intent. Avoid "
                                "excessive rewriting."
                            ),
                        },
                        {
                            "role": "system",
                            "content": f"Mode: {mode}. Instruction: {prompt}",
                        },
                        {"role": "user", "content": transcript},
                    ],
                )
                text = (completion.choices[0].message.content or "").strip()
                if not text:
                    raise RuntimeError("Rewrite response was empty.")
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
                    raise RuntimeError("Rewrite was cancelled.") from None
                if attempt < self.settings.retry_attempts:
                    self._sleep(self.settings.retry_backoff_seconds * attempt)
        assert last_error is not None
        raise RuntimeError(
            f"Rewrite failed after {self.settings.retry_attempts} attempts."
        ) from None

    def _build_client(self) -> AzureOpenAI:
        if not self.settings.azure_openai_endpoint:
            raise RuntimeError("AZURE_OPENAI_ENDPOINT is required for rewriting")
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
