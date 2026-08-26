from __future__ import annotations

import tempfile

import numpy as np
import pytest

from src.capabilities.dictation.audio import AudioRecorder


class FakeStream:
    def __init__(
        self,
        *,
        start_error=None,
        stop_error=None,
        close_error=None,
        **kwargs,
    ):
        self.kwargs = kwargs
        self.start_error = start_error
        self.stop_error = stop_error
        self.close_error = close_error
        self.started = False
        self.stopped = False
        self.closed = False

    def start(self):
        self.started = True
        if self.start_error is not None:
            raise self.start_error

    def stop(self):
        self.stopped = True
        if self.stop_error is not None:
            raise self.stop_error

    def close(self):
        self.closed = True
        if self.close_error is not None:
            raise self.close_error


class FakeTimer:
    def __init__(self, interval, callback):
        self.interval = interval
        self.callback = callback
        self.daemon = False
        self.started = False
        self.cancelled = False

    def start(self):
        self.started = True

    def cancel(self):
        self.cancelled = True

    def fire(self):
        if not self.cancelled:
            self.callback()


@pytest.fixture
def timers(monkeypatch):
    created = []

    def timer_factory(interval, callback):
        timer = FakeTimer(interval, callback)
        created.append(timer)
        return timer

    monkeypatch.setattr(
        "src.capabilities.dictation.audio.threading.Timer",
        timer_factory,
    )
    return created


def test_dictation_recorder_captures_hold_audio(settings, monkeypatch, timers):
    streams = []
    writes = []

    def stream_factory(**kwargs):
        stream = FakeStream(**kwargs)
        streams.append(stream)
        return stream

    monkeypatch.setattr(
        "src.capabilities.dictation.audio.sd.InputStream",
        stream_factory,
    )
    monkeypatch.setattr(
        "src.capabilities.dictation.audio.sf.write",
        lambda path, audio, rate, subtype: writes.append((path, audio, rate, subtype)),
    )
    recorder = AudioRecorder(settings)

    recorder.start()
    recorder.start()
    recorder._on_audio_frame(np.array([[0.1], [0.2]]), 2, None, None)
    path = recorder.stop_and_save()

    assert len(streams) == 1
    assert streams[0].started and streams[0].stopped and streams[0].closed
    assert recorder.is_recording is False
    assert timers[0].interval == settings.max_record_seconds
    assert timers[0].started and timers[0].cancelled
    assert path.exists()
    assert writes[0][0] == path
    assert writes[0][2:] == (16000, "PCM_16")
    np.testing.assert_array_equal(writes[0][1], np.array([[0.1], [0.2]]))

    recorder.cleanup_file(path)
    assert not path.exists()


def test_dictation_recorder_rejects_empty_capture(settings, monkeypatch, timers):
    stream = FakeStream()
    monkeypatch.setattr(
        "src.capabilities.dictation.audio.sd.InputStream",
        lambda **kwargs: stream,
    )
    recorder = AudioRecorder(settings)
    recorder.start()

    with pytest.raises(RuntimeError, match="No audio captured"):
        recorder.stop_and_save()

    assert recorder.is_recording is False
    assert stream.stopped and stream.closed
    assert timers[0].cancelled


def test_dictation_recorder_cleans_file_when_write_fails(
    settings,
    monkeypatch,
    timers,
):
    stream = FakeStream()
    monkeypatch.setattr(
        "src.capabilities.dictation.audio.sd.InputStream",
        lambda **kwargs: stream,
    )

    def fail_write(path, audio, rate, subtype):
        raise RuntimeError("write failed")

    monkeypatch.setattr("src.capabilities.dictation.audio.sf.write", fail_write)
    recorder = AudioRecorder(settings)
    recorder.start()
    recorder._on_audio_frame(np.array([[0.1]]), 1, None, None)

    with pytest.raises(RuntimeError, match="write failed"):
        recorder.stop_and_save()

    assert list(settings.temp_audio_dir.glob("*.wav")) == []


def test_dictation_recorder_cleans_partial_file_when_creation_fails(
    settings,
    monkeypatch,
    timers,
):
    stream = FakeStream()
    monkeypatch.setattr(
        "src.capabilities.dictation.audio.sd.InputStream",
        lambda **kwargs: stream,
    )
    real_named_temporary_file = tempfile.NamedTemporaryFile

    class FailingTemporaryFile:
        def __init__(self, **kwargs):
            self.file = real_named_temporary_file(**kwargs)

        def __enter__(self):
            return self.file

        def __exit__(self, exc_type, exc, traceback):
            self.file.close()
            raise OSError("temporary file finalization failed")

    monkeypatch.setattr(
        "src.capabilities.dictation.audio.tempfile.NamedTemporaryFile",
        FailingTemporaryFile,
    )
    recorder = AudioRecorder(settings)
    recorder.start()
    recorder._on_audio_frame(np.array([[0.1]]), 1, None, None)

    with pytest.raises(OSError, match="temporary file finalization failed"):
        recorder.stop_and_save()

    assert list(settings.temp_audio_dir.glob("*.wav")) == []


def test_dictation_recorder_closes_stream_when_start_fails(
    settings,
    monkeypatch,
    timers,
):
    stream = FakeStream(
        start_error=RuntimeError("start failed"),
        close_error=RuntimeError("close failed"),
    )
    monkeypatch.setattr(
        "src.capabilities.dictation.audio.sd.InputStream",
        lambda **kwargs: stream,
    )
    recorder = AudioRecorder(settings)

    with pytest.raises(RuntimeError, match="start failed"):
        recorder.start()

    assert stream.stopped and stream.closed
    assert recorder.is_recording is False
    assert timers == []


@pytest.mark.parametrize(
    ("stop_error", "close_error", "expected_error"),
    [
        (RuntimeError("stop failed"), None, "stop failed"),
        (None, RuntimeError("close failed"), "close failed"),
        (RuntimeError("stop failed"), RuntimeError("close failed"), "stop failed"),
    ],
)
def test_dictation_recorder_resets_state_and_closes_on_shutdown_failure(
    settings,
    monkeypatch,
    timers,
    stop_error,
    close_error,
    expected_error,
):
    stream = FakeStream(stop_error=stop_error, close_error=close_error)
    monkeypatch.setattr(
        "src.capabilities.dictation.audio.sd.InputStream",
        lambda **kwargs: stream,
    )
    recorder = AudioRecorder(settings)
    recorder.start()
    recorder._on_audio_frame(np.array([[0.1]]), 1, None, None)

    with pytest.raises(RuntimeError, match=expected_error):
        recorder.stop_and_save()

    assert stream.stopped and stream.closed
    assert recorder.is_recording is False
    assert timers[0].cancelled
    with pytest.raises(RuntimeError, match="Recording is not active"):
        recorder.stop_and_save()


def test_dictation_recorder_stops_at_limit_and_saves_on_release(
    settings,
    monkeypatch,
    timers,
):
    stream = FakeStream()
    writes = []
    monkeypatch.setattr(
        "src.capabilities.dictation.audio.sd.InputStream",
        lambda **kwargs: stream,
    )
    monkeypatch.setattr(
        "src.capabilities.dictation.audio.sf.write",
        lambda path, audio, rate, subtype: writes.append((path, audio, rate, subtype)),
    )
    recorder = AudioRecorder(settings)
    recorder.start()
    recorder._on_audio_frame(np.array([[0.1], [0.2]]), 2, None, None)

    timers[0].fire()

    assert stream.stopped and stream.closed
    assert recorder.is_recording is False
    assert writes == []

    path = recorder.stop_and_save()

    np.testing.assert_array_equal(writes[0][1], np.array([[0.1], [0.2]]))
    recorder.cleanup_file(path)
