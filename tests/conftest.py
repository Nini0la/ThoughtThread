from __future__ import annotations

from pathlib import Path

import pytest

from src.config import Settings


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    return Settings(
        azure_openai_endpoint="https://example.openai.azure.com/",
        azure_openai_api_key="test-key",
        azure_openai_api_version="2024-10-21",
        whisper_deployment_name="whisper",
        gpt_deployment_name="gpt",
        memory_db_path=tmp_path / "memory.sqlite3",
        hotkey="<ctrl>+<shift>+space",
        audio_sample_rate=16000,
        audio_channels=1,
        max_record_seconds=30,
        temp_audio_dir=tmp_path,
        retry_backoff_seconds=0.25,
    )
