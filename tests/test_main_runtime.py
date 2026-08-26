from __future__ import annotations

import sys
from dataclasses import replace
from types import SimpleNamespace

import src.main as main_module


class FakeReadAloud:
    def __init__(self):
        self.waited = False
        self.stopped = False

    def read_selection(self):
        return SimpleNamespace(message="Reading selected text aloud.")

    def activate(self):
        return SimpleNamespace(message="Read-aloud activated.")

    def stop(self):
        self.stopped = True
        return SimpleNamespace(message="Read-aloud stopped.")

    def wait(self):
        self.waited = True


class InterruptingHotkeyListener:
    def __init__(self, bindings):
        self.bindings = bindings
        self.started = False
        self.stopped = False

    def start(self):
        self.started = True

    def join(self):
        raise KeyboardInterrupt

    def stop(self):
        self.stopped = True


class FakeRetention:
    def __init__(self, event_store, memory_store, *, interval_seconds):
        self.event_store = event_store
        self.memory_store = memory_store
        self.interval_seconds = interval_seconds
        self.started = False
        self.stopped = False

    def start(self):
        self.started = True

    def stop(self):
        self.stopped = True


def test_read_aloud_cli_does_not_build_memory_assistant(settings, monkeypatch):
    read_aloud = FakeReadAloud()
    monkeypatch.setattr(sys, "argv", ["thoughtthread", "read-aloud"])
    monkeypatch.setattr(main_module.Settings, "from_env", lambda: settings)
    monkeypatch.setattr(
        main_module,
        "build_read_aloud_service",
        lambda current_settings: read_aloud,
    )
    monkeypatch.setattr(
        main_module,
        "build_assistant",
        lambda current_settings: (_ for _ in ()).throw(
            AssertionError("read-aloud must not open memory storage")
        ),
    )

    main_module.main()

    assert read_aloud.waited is True


def test_listener_keeps_read_aloud_when_dictation_is_unconfigured(
    settings,
    monkeypatch,
):
    settings = replace(
        settings,
        azure_openai_endpoint=None,
        azure_openai_api_key=None,
    )
    read_aloud = FakeReadAloud()
    listeners = []
    retentions = []

    def listener_factory(bindings):
        listener = InterruptingHotkeyListener(bindings)
        listeners.append(listener)
        return listener

    monkeypatch.setattr(
        main_module,
        "build_read_aloud_service",
        lambda current_settings: read_aloud,
    )
    monkeypatch.setattr(main_module, "GlobalHotkeyListener", listener_factory)
    monkeypatch.setattr(
        main_module,
        "build_assistant",
        lambda current_settings: SimpleNamespace(events=object(), store=object()),
    )
    monkeypatch.setattr(
        main_module,
        "RetentionService",
        lambda *args, **kwargs: retentions.append(FakeRetention(*args, **kwargs)) or retentions[-1],
    )

    main_module._listen(settings)

    assert len(listeners) == 1
    assert listeners[0].started and listeners[0].stopped
    assert len(retentions) == 1
    assert retentions[0].started and retentions[0].stopped
    assert read_aloud.stopped is True
