from __future__ import annotations

from src.capabilities.read_aloud.service import ReadAloudService, ReadAloudStatus
from src.platform_adapters.speech import PlaybackState


class FakeSelectionReader:
    def __init__(self, text):
        self.text = text
        self.calls = 0

    def read_selected_text(self):
        self.calls += 1
        return self.text


class FakeSpeechPlayer:
    def __init__(self):
        self.state = PlaybackState.IDLE
        self.spoken = []
        self.waited = False

    def speak(self, text):
        self.spoken.append(text)
        self.state = PlaybackState.SPEAKING

    def pause(self):
        self.state = PlaybackState.PAUSED

    def resume(self):
        self.state = PlaybackState.SPEAKING

    def stop(self):
        self.state = PlaybackState.IDLE

    def wait(self):
        self.waited = True
        self.state = PlaybackState.IDLE


def test_read_aloud_starts_selected_text_without_persisting_anything():
    reader = FakeSelectionReader("A useful paragraph")
    player = FakeSpeechPlayer()
    service = ReadAloudService(reader, player)

    result = service.read_selection()

    assert result.status == ReadAloudStatus.STARTED
    assert result.character_count == 18
    assert player.spoken == ["A useful paragraph"]


def test_read_aloud_handles_empty_selection():
    player = FakeSpeechPlayer()
    service = ReadAloudService(FakeSelectionReader(""), player)

    result = service.read_selection()

    assert result.status == ReadAloudStatus.NO_SELECTION
    assert player.spoken == []


def test_read_aloud_activation_toggles_pause_and_resume_without_recapturing():
    reader = FakeSelectionReader("Read this")
    player = FakeSpeechPlayer()
    service = ReadAloudService(reader, player)

    assert service.activate().status == ReadAloudStatus.STARTED
    assert service.activate().status == ReadAloudStatus.PAUSED
    assert service.activate().status == ReadAloudStatus.RESUMED

    assert reader.calls == 1
    assert player.state == PlaybackState.SPEAKING


def test_read_aloud_stop_is_idempotent():
    player = FakeSpeechPlayer()
    service = ReadAloudService(FakeSelectionReader("Read this"), player)
    service.activate()

    assert service.stop().status == ReadAloudStatus.STOPPED
    assert service.stop().status == ReadAloudStatus.IDLE
