from __future__ import annotations

import os
import tempfile
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Settings:
    azure_openai_endpoint: str | None
    azure_openai_api_key: str | None
    azure_openai_api_version: str
    whisper_deployment_name: str
    gpt_deployment_name: str
    memory_db_path: Path
    hotkey: str
    audio_sample_rate: int
    audio_channels: int
    max_record_seconds: int
    read_aloud_hotkey: str = "<ctrl>+<shift>+r"
    read_aloud_stop_hotkey: str = "<ctrl>+<shift>+x"
    speech_voice: str | None = None
    speech_rate: int | None = None
    enable_polishing: bool = True
    default_rewrite_mode: str = "clean_prose"
    audio_dtype: str = "float32"
    temp_audio_dir: Path = Path(tempfile.gettempdir())
    retry_attempts: int = 3
    retry_backoff_seconds: float = 1.0
    use_azure_ad_auth: bool = False
    azure_request_timeout_seconds: float = 30.0
    dictation_exact_retention_days: int = 7
    dictation_summary_retention_days: int = 30
    dictation_excluded_applications: tuple[str, ...] = ()
    retention_cleanup_interval_seconds: float = 60.0

    @classmethod
    def from_env(cls) -> "Settings":
        return cls(
            azure_openai_endpoint=_optional_env("AZURE_OPENAI_ENDPOINT"),
            azure_openai_api_key=_optional_env("AZURE_OPENAI_API_KEY"),
            azure_openai_api_version=os.getenv("AZURE_OPENAI_API_VERSION", "2024-06-01"),
            whisper_deployment_name=os.getenv("WHISPER_DEPLOYMENT_NAME", "whisper"),
            gpt_deployment_name=os.getenv("GPT_DEPLOYMENT_NAME", "gpt-4o-mini"),
            memory_db_path=Path(os.getenv("MEMORY_DB_PATH", ".thoughtthread/memory.sqlite3")),
            hotkey=os.getenv(
                "HOTKEY",
                os.getenv("PUSH_TO_TALK_HOTKEY", "<ctrl>+<shift>+space"),
            ),
            audio_sample_rate=int(
                os.getenv("AUDIO_SAMPLE_RATE", os.getenv("SAMPLE_RATE_HZ", "16000"))
            ),
            audio_channels=int(os.getenv("AUDIO_CHANNELS", "1")),
            max_record_seconds=int(os.getenv("MAX_RECORD_SECONDS", "30")),
            read_aloud_hotkey=os.getenv("READ_ALOUD_HOTKEY", "<ctrl>+<shift>+r"),
            read_aloud_stop_hotkey=os.getenv(
                "READ_ALOUD_STOP_HOTKEY",
                "<ctrl>+<shift>+x",
            ),
            speech_voice=_optional_env("SPEECH_VOICE"),
            speech_rate=_optional_int("SPEECH_RATE"),
            enable_polishing=_read_bool("ENABLE_POLISHING", True),
            default_rewrite_mode=os.getenv(
                "DEFAULT_REWRITE_MODE",
                "clean_prose",
            ).strip(),
            audio_dtype=os.getenv("AUDIO_DTYPE", "float32").strip(),
            temp_audio_dir=Path(os.getenv("TEMP_AUDIO_DIR", tempfile.gettempdir())),
            retry_attempts=int(os.getenv("RETRY_ATTEMPTS", "3")),
            retry_backoff_seconds=float(os.getenv("RETRY_BACKOFF_SECONDS", "1.0")),
            use_azure_ad_auth=_read_bool("USE_AZURE_AD_AUTH", False),
            azure_request_timeout_seconds=float(os.getenv("AZURE_REQUEST_TIMEOUT_SECONDS", "30")),
            dictation_exact_retention_days=int(os.getenv("DICTATION_EXACT_RETENTION_DAYS", "7")),
            dictation_summary_retention_days=int(
                os.getenv("DICTATION_SUMMARY_RETENTION_DAYS", "30")
            ),
            dictation_excluded_applications=_read_csv("DICTATION_EXCLUDED_APPLICATIONS"),
            retention_cleanup_interval_seconds=float(
                os.getenv("RETENTION_CLEANUP_INTERVAL_SECONDS", "60")
            ),
        )

    @property
    def azure_configured(self) -> bool:
        return bool(
            self.azure_openai_endpoint and (self.azure_openai_api_key or self.use_azure_ad_auth)
        )

    def validate_dictation(self) -> None:
        self.validate_transcription()
        missing = []
        if self.enable_polishing and not self.gpt_deployment_name:
            missing.append("GPT_DEPLOYMENT_NAME")
        if missing:
            raise ValueError("Missing required dictation configuration: " + ", ".join(missing))

    def validate_transcription(self) -> None:
        missing = []
        if not self.azure_openai_endpoint:
            missing.append("AZURE_OPENAI_ENDPOINT")
        if not self.whisper_deployment_name:
            missing.append("WHISPER_DEPLOYMENT_NAME")
        if not self.use_azure_ad_auth and not self.azure_openai_api_key:
            missing.append("AZURE_OPENAI_API_KEY (or USE_AZURE_AD_AUTH=true)")
        if missing:
            raise ValueError("Missing required transcription configuration: " + ", ".join(missing))
        if self.audio_sample_rate <= 0 or self.audio_channels <= 0:
            raise ValueError("Audio sample rate and channels must be positive")
        if self.max_record_seconds <= 0:
            raise ValueError("MAX_RECORD_SECONDS must be positive")
        if self.retry_attempts <= 0 or self.retry_backoff_seconds < 0:
            raise ValueError("Retry attempts must be positive and backoff cannot be negative")
        if self.azure_request_timeout_seconds <= 0:
            raise ValueError("AZURE_REQUEST_TIMEOUT_SECONDS must be positive")
        if self.dictation_exact_retention_days < 0:
            raise ValueError("DICTATION_EXACT_RETENTION_DAYS cannot be negative")
        if self.dictation_summary_retention_days < 0:
            raise ValueError("DICTATION_SUMMARY_RETENTION_DAYS cannot be negative")
        if self.retention_cleanup_interval_seconds <= 0:
            raise ValueError("RETENTION_CLEANUP_INTERVAL_SECONDS must be positive")

    def excludes_dictation_content(self, application: str | None) -> bool:
        if not application:
            return True
        normalized = application.casefold()
        return any(value.casefold() in normalized for value in self.dictation_excluded_applications)


def _optional_env(name: str) -> str | None:
    value = os.getenv(name)
    if value is None:
        return None
    value = value.strip()
    return value or None


def _optional_int(name: str) -> int | None:
    value = _optional_env(name)
    return int(value) if value is not None else None


def _read_bool(name: str, default: bool) -> bool:
    value = _optional_env(name)
    if value is None:
        return default
    return value.lower() in {"1", "true", "yes", "on"}


def _read_csv(name: str) -> tuple[str, ...]:
    value = _optional_env(name)
    if value is None:
        return ()
    return tuple(part.strip() for part in value.split(",") if part.strip())
