from __future__ import annotations

import logging
import tempfile
import threading
from pathlib import Path

import numpy as np
import sounddevice as sd
import soundfile as sf

from src.config import Settings


class AudioRecorder:
    def __init__(
        self,
        settings: Settings,
        logger: logging.Logger | None = None,
    ) -> None:
        self.settings = settings
        self.logger = logger or logging.getLogger(__name__)
        self._stream: sd.InputStream | None = None
        self._frames: list[np.ndarray] = []
        self._condition = threading.Condition(threading.RLock())
        self._is_recording = False
        self._stopping = False
        self._capture_pending = False
        self._shutdown_error: Exception | None = None
        self._timer: threading.Timer | None = None

    @property
    def is_recording(self) -> bool:
        with self._condition:
            return self._is_recording

    def start(self) -> None:
        stream: sd.InputStream | None = None
        timer: threading.Timer | None = None
        failure: Exception | None = None

        with self._condition:
            while self._stopping:
                self._condition.wait()
            if self._is_recording:
                self.logger.debug("Audio recording already active; ignoring start")
                return
            self._frames = []
            self._capture_pending = False
            self._shutdown_error = None
            try:
                stream = sd.InputStream(
                    samplerate=self.settings.audio_sample_rate,
                    channels=self.settings.audio_channels,
                    dtype=self.settings.audio_dtype,
                    callback=self._on_audio_frame,
                )
                self._stream = stream
                self._is_recording = True
                stream.start()
                timer = threading.Timer(
                    self.settings.max_record_seconds,
                    self._stop_at_recording_limit,
                )
                timer.daemon = True
                self._timer = timer
                timer.start()
            except Exception as exc:
                failure = exc
                self._stream = None
                self._timer = None
                self._is_recording = False
                self._stopping = stream is not None

        if failure is None:
            return

        self._cancel_timer(timer)
        if stream is not None:
            shutdown_error = self._shutdown_stream(stream)
            if shutdown_error is not None:
                self.logger.warning(
                    "Unable to fully close audio stream after start failure (%s).",
                    type(shutdown_error).__name__,
                )
        with self._condition:
            self._frames = []
            self._stopping = False
            self._condition.notify_all()
        raise failure

    def stop_and_save(self) -> Path:
        stream: sd.InputStream | None = None
        timer: threading.Timer | None = None
        frames: list[np.ndarray] = []
        shutdown_error: Exception | None = None
        stopping_capture = False

        with self._condition:
            while self._stopping:
                self._condition.wait()
            if self._is_recording:
                stopping_capture = True
                stream = self._stream
                timer = self._timer
                self._stream = None
                self._timer = None
                self._is_recording = False
                self._stopping = True
            elif self._capture_pending:
                frames = self._frames
                self._frames = []
                shutdown_error = self._shutdown_error
                self._capture_pending = False
                self._shutdown_error = None
            else:
                raise RuntimeError("Recording is not active.")

        if stopping_capture:
            self._cancel_timer(timer)
            if stream is None:
                shutdown_error = RuntimeError("Recording stream is unavailable.")
            else:
                shutdown_error = self._shutdown_stream(stream)
            with self._condition:
                frames = self._frames
                self._frames = []
                self._stopping = False
                self._condition.notify_all()

        if shutdown_error is not None:
            raise shutdown_error
        if not frames:
            raise RuntimeError("No audio captured.")

        audio = np.concatenate(frames, axis=0)
        self.settings.temp_audio_dir.mkdir(parents=True, exist_ok=True)
        path: Path | None = None
        try:
            with tempfile.NamedTemporaryFile(
                prefix="thoughtthread-dictation-",
                suffix=".wav",
                dir=self.settings.temp_audio_dir,
                delete=False,
            ) as temporary_file:
                path = Path(temporary_file.name)
            sf.write(
                path,
                audio,
                self.settings.audio_sample_rate,
                subtype="PCM_16",
            )
        except BaseException:
            if path is not None:
                self.cleanup_file(path)
            raise
        return path

    def cleanup_file(self, path: Path) -> None:
        last_error: OSError | None = None
        for _ in range(3):
            try:
                path.unlink(missing_ok=True)
                return
            except OSError as exc:
                last_error = exc
        assert last_error is not None
        raise RuntimeError(
            f"Unable to clean temporary audio file ({type(last_error).__name__})."
        ) from None

    def _on_audio_frame(self, indata, frames, time_info, status) -> None:  # noqa: ANN001
        if status:
            self.logger.warning("Audio input reported a status condition.")
        with self._condition:
            if self._is_recording or self._stopping:
                self._frames.append(indata.copy())

    def _stop_at_recording_limit(self) -> None:
        with self._condition:
            if not self._is_recording:
                return
            stream = self._stream
            self._stream = None
            self._timer = None
            self._is_recording = False
            self._stopping = True

        shutdown_error = self._shutdown_stream(stream) if stream is not None else None
        if shutdown_error is not None:
            self.logger.error(
                "Could not fully close audio stream at the recording limit (%s).",
                type(shutdown_error).__name__,
            )

        with self._condition:
            self._capture_pending = True
            self._shutdown_error = shutdown_error
            self._stopping = False
            self._condition.notify_all()

    def _shutdown_stream(self, stream: sd.InputStream) -> Exception | None:
        shutdown_error: Exception | None = None
        try:
            stream.stop()
        except Exception as exc:
            shutdown_error = exc

        try:
            stream.close()
        except Exception as exc:
            if shutdown_error is None:
                shutdown_error = exc
            else:
                self.logger.warning(
                    "Audio stream close also failed (%s).",
                    type(exc).__name__,
                )
        return shutdown_error

    def _cancel_timer(self, timer: threading.Timer | None) -> None:
        if timer is None:
            return
        try:
            timer.cancel()
        except Exception as exc:
            self.logger.warning(
                "Unable to cancel recording timer (%s).",
                type(exc).__name__,
            )
