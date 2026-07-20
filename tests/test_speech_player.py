from __future__ import annotations

import signal

from src.platform_adapters.speech import PlaybackState, SaySpeechPlayer


class FakeStdin:
    def __init__(self):
        self.writes = []
        self.closed = False

    def write(self, text):
        self.writes.append(text)

    def close(self):
        self.closed = True


class FakeProcess:
    next_pid = 100

    def __init__(self):
        self.stdin = FakeStdin()
        self.pid = FakeProcess.next_pid
        FakeProcess.next_pid += 1
        self.returncode = None
        self.terminated = False
        self.killed = False

    def poll(self):
        return self.returncode

    def terminate(self):
        self.terminated = True
        self.returncode = 0

    def kill(self):
        self.killed = True
        self.returncode = -9

    def wait(self, timeout=None):
        self.returncode = 0
        return self.returncode


def test_say_player_streams_text_and_configures_voice_and_rate():
    calls = []

    def popen(command, **kwargs):
        process = FakeProcess()
        calls.append((command, kwargs, process))
        return process

    player = SaySpeechPlayer(voice="Samantha", rate=190, popen=popen)
    player.speak("hello from ThoughtThread")

    command, kwargs, process = calls[0]
    assert command == ["say", "-v", "Samantha", "-r", "190"]
    assert kwargs["text"] is True
    assert process.stdin.writes == ["hello from ThoughtThread"]
    assert process.stdin.closed is True
    assert player.state == PlaybackState.SPEAKING


def test_say_player_pause_resume_and_stop_signal_the_process():
    process = FakeProcess()
    signals = []
    player = SaySpeechPlayer(
        popen=lambda *args, **kwargs: process,
        signal_process=lambda pid, sig: signals.append((pid, sig)),
    )
    player.speak("hello")

    player.pause()
    assert player.state == PlaybackState.PAUSED
    player.resume()
    assert player.state == PlaybackState.SPEAKING
    player.stop()

    assert signals == [(process.pid, signal.SIGSTOP), (process.pid, signal.SIGCONT)]
    assert process.terminated is True
    assert player.state == PlaybackState.IDLE


def test_say_player_replaces_current_playback():
    processes = [FakeProcess(), FakeProcess()]
    player = SaySpeechPlayer(popen=lambda *args, **kwargs: processes.pop(0))

    player.speak("first")
    first = player._process
    player.speak("second")

    assert first is not None and first.terminated is True
    assert player.state == PlaybackState.SPEAKING
