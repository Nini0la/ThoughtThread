from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Protocol

from src.platform_adapters.speech import PlaybackState, SpeechPlayer


class SelectedTextReader(Protocol):
    def read_selected_text(self) -> str: ...


class ReadAloudStatus(str, Enum):
    STARTED = "started"
    PAUSED = "paused"
    RESUMED = "resumed"
    STOPPED = "stopped"
    NO_SELECTION = "no_selection"
    IDLE = "idle"


@dataclass(frozen=True)
class ReadAloudResult:
    status: ReadAloudStatus
    message: str
    character_count: int = 0


class ReadAloudService:
    def __init__(
        self,
        selection_reader: SelectedTextReader,
        speech_player: SpeechPlayer,
    ) -> None:
        self._selection_reader = selection_reader
        self._speech_player = speech_player

    @property
    def state(self) -> PlaybackState:
        return self._speech_player.state

    def activate(self) -> ReadAloudResult:
        if self._speech_player.state == PlaybackState.SPEAKING:
            self._speech_player.pause()
            return ReadAloudResult(ReadAloudStatus.PAUSED, "Read-aloud paused.")
        if self._speech_player.state == PlaybackState.PAUSED:
            self._speech_player.resume()
            return ReadAloudResult(ReadAloudStatus.RESUMED, "Read-aloud resumed.")
        return self.read_selection()

    def read_selection(self) -> ReadAloudResult:
        text = self._selection_reader.read_selected_text()
        if not text:
            return ReadAloudResult(
                ReadAloudStatus.NO_SELECTION,
                "No selected text was available.",
            )
        self._speech_player.speak(text)
        return ReadAloudResult(
            ReadAloudStatus.STARTED,
            "Reading selected text aloud.",
            character_count=len(text),
        )

    def stop(self) -> ReadAloudResult:
        if self._speech_player.state == PlaybackState.IDLE:
            return ReadAloudResult(ReadAloudStatus.IDLE, "Read-aloud is already idle.")
        self._speech_player.stop()
        return ReadAloudResult(ReadAloudStatus.STOPPED, "Read-aloud stopped.")

    def wait(self) -> None:
        self._speech_player.wait()
