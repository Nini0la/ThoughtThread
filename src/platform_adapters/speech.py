from __future__ import annotations

import os
import signal
import subprocess
import threading
from collections.abc import Callable
from enum import Enum
from typing import IO, Protocol


class PlaybackState(str, Enum):
    IDLE = "idle"
    SPEAKING = "speaking"
    PAUSED = "paused"


class SpeechPlayer(Protocol):
    @property
    def state(self) -> PlaybackState: ...

    def speak(self, text: str) -> None: ...

    def pause(self) -> None: ...

    def resume(self) -> None: ...

    def stop(self) -> None: ...

    def wait(self) -> None: ...


class SaySpeechPlayer:
    def __init__(
        self,
        *,
        voice: str | None = None,
        rate: int | None = None,
        popen: Callable[..., subprocess.Popen[str]] = subprocess.Popen,
        signal_process: Callable[[int, int], None] = os.kill,
    ) -> None:
        self._voice = voice
        self._rate = rate
        self._popen = popen
        self._signal_process = signal_process
        self._process: subprocess.Popen[str] | None = None
        self._state = PlaybackState.IDLE
        self._lock = threading.RLock()

    @property
    def state(self) -> PlaybackState:
        with self._lock:
            if self._process is not None and self._process.poll() is not None:
                self._process = None
                self._state = PlaybackState.IDLE
            return self._state

    def speak(self, text: str) -> None:
        if not text.strip():
            raise ValueError("Cannot speak empty text")
        with self._lock:
            self.stop()
            command = ["say"]
            if self._voice:
                command.extend(["-v", self._voice])
            if self._rate is not None:
                command.extend(["-r", str(self._rate)])
            process = self._popen(
                command,
                stdin=subprocess.PIPE,
                text=True,
            )
            stdin = process.stdin
            if stdin is None:
                process.terminate()
                raise RuntimeError("Could not stream text to the macOS speech process")
            self._write_and_close(stdin, text)
            self._process = process
            self._state = PlaybackState.SPEAKING

    def pause(self) -> None:
        with self._lock:
            if self.state != PlaybackState.SPEAKING or self._process is None:
                return
            self._signal_process(self._process.pid, signal.SIGSTOP)
            self._state = PlaybackState.PAUSED

    def resume(self) -> None:
        with self._lock:
            if self.state != PlaybackState.PAUSED or self._process is None:
                return
            self._signal_process(self._process.pid, signal.SIGCONT)
            self._state = PlaybackState.SPEAKING

    def stop(self) -> None:
        with self._lock:
            process = self._process
            self._process = None
            self._state = PlaybackState.IDLE
            if process is None or process.poll() is not None:
                return
            process.terminate()
            try:
                process.wait(timeout=1)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()

    def wait(self) -> None:
        with self._lock:
            process = self._process
        if process is not None:
            process.wait()
        with self._lock:
            if self._process is process:
                self._process = None
                self._state = PlaybackState.IDLE

    @staticmethod
    def _write_and_close(stdin: IO[str], text: str) -> None:
        try:
            stdin.write(text)
        finally:
            stdin.close()
