from __future__ import annotations

import numpy as np
import pytest

from src.capabilities.dictation.audio import AudioRecorder


class FakeStream:
    def __init__(self, **kwargs):
        self.kwargs = kwargs
        self.started = False
        self.stopped = False
        self.closed = False

    def start(self):
        self.started = True

    def stop(self):
        self.stopped = True

    def close(self):
        self.closed = True


def test_dictation_recorder_captures_hold_audio(settings, monkeypatch):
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
        lambda path, audio, rate, subtype: writes.append(
            (path, audio, rate, subtype)
        ),
    )
    recorder = AudioRecorder(settings)

    recorder.start()
    recorder.start()
    recorder._on_audio_frame(np.array([[0.1], [0.2]]), 2, None, None)
    path = recorder.stop_and_save()

    assert len(streams) == 1
    assert streams[0].started and streams[0].stopped and streams[0].closed
    assert recorder.is_recording is False
    assert path.exists()
    assert writes[0][0] == path
    assert writes[0][2:] == (16000, "PCM_16")
    np.testing.assert_array_equal(writes[0][1], np.array([[0.1], [0.2]]))

    recorder.cleanup_file(path)
    assert not path.exists()


def test_dictation_recorder_rejects_empty_capture(settings, monkeypatch):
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
