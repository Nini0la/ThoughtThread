from __future__ import annotations

import argparse
import logging
from dataclasses import replace
from pathlib import Path
import uuid

try:
    from dotenv import load_dotenv
except ImportError:  # pragma: no cover
    load_dotenv = None

from src.audio_recorder import AudioRecorder
from src.classifier import Classifier
from src.config import Settings
from src.capabilities.read_aloud import ReadAloudService
from src.capabilities.dictation.audio import AudioRecorder as DictationAudioRecorder
from src.capabilities.dictation.hotkey import PushToTalkHotkeyListener
from src.capabilities.dictation.injection import TextInjector
from src.capabilities.dictation.rewrite import RewriteService
from src.capabilities.dictation.routing import ModeRouter
from src.capabilities.dictation.service import DictationService
from src.capabilities.dictation.transcription import (
    TranscriptionService as DictationTranscriptionService,
)
from src.events import EventProjector, EventStore, NewInteractionEvent
from src.memory_store import MemoryStore, NewMemoryEntry
from src.platform_adapters.clipboard import MacPasteboard
from src.platform_adapters.active_application import MacActiveApplicationDetector
from src.platform_adapters.hotkeys import GlobalHotkeyListener
from src.platform_adapters.selection import (
    PynputCopyCommand,
    PynputPasteCommand,
    SelectionReader,
)
from src.platform_adapters.speech import SaySpeechPlayer
from src.query_router import QueryRouter
from src.retention import RetentionService
from src.response_service import ResponseService
from src.transcription_service import TranscriptionService


class ThoughtThreadAssistant:
    def __init__(
        self,
        store: MemoryStore,
        event_store: EventStore | None = None,
    ) -> None:
        self.store = store
        self.events = event_store or EventStore(store.db_path)
        self.classifier = Classifier()
        self.router = QueryRouter()
        self.responses = ResponseService(store)

    def handle_text(self, text: str) -> str:
        routed = self.router.route(text)
        if routed.intent == "retrieval":
            return self.ask(routed.cleaned_text)
        return self.capture(routed.cleaned_text)

    def capture(self, text: str) -> str:
        classified = self.classifier.classify(text)
        event = self.events.append(
            NewInteractionEvent(
                interaction_id=str(uuid.uuid4()),
                source="explicit_text",
                capability="memory",
                event_type="memory_capture",
                stage="captured",
                outcome="succeeded",
                raw_text=text,
                processed_text=classified.cleaned_text,
                summary=classified.cleaned_text,
            )
        )
        entry = self.store.add_entry(
            NewMemoryEntry(
                raw_transcript=text,
                cleaned_text=classified.cleaned_text,
                entry_type=classified.entry_type,
                due_at=classified.due_at,
                tags=classified.tags,
                metadata_json=classified.metadata_json,
                source_event_id=event.id,
            )
        )
        return f"Captured [{entry.entry_type}]: {entry.cleaned_text}"

    def ask(self, question: str) -> str:
        return self.responses.answer(question)


def build_assistant(settings: Settings | None = None) -> ThoughtThreadAssistant:
    settings = settings or Settings.from_env()
    store = MemoryStore(
        settings.memory_db_path,
        dictation_summary_retention_days=settings.dictation_summary_retention_days,
    )
    events = EventStore(
        settings.memory_db_path,
        exact_retention_days=settings.dictation_exact_retention_days,
        excluded_applications=settings.dictation_excluded_applications,
    )
    return ThoughtThreadAssistant(store, events)


def capture(text: str, db_path: str | Path | None = None) -> str:
    settings = Settings.from_env()
    if db_path is not None:
        settings = _settings_with_db(settings, Path(db_path))
    return build_assistant(settings).capture(text)


def ask(question: str, db_path: str | Path | None = None) -> str:
    settings = Settings.from_env()
    if db_path is not None:
        settings = _settings_with_db(settings, Path(db_path))
    return build_assistant(settings).ask(question)


def main() -> None:
    if load_dotenv:
        load_dotenv()
    parser = argparse.ArgumentParser(description="ThoughtThread assistant")
    subparsers = parser.add_subparsers(dest="command")

    capture_parser = subparsers.add_parser("capture", help="Capture text into memory")
    capture_parser.add_argument("text", nargs="+")

    ask_parser = subparsers.add_parser("ask", help="Ask a retrieval question")
    ask_parser.add_argument("question", nargs="+")

    handle_parser = subparsers.add_parser("text", help="Route text as capture or retrieval")
    handle_parser.add_argument("text", nargs="+")

    subparsers.add_parser("voice-once", help="Record once, transcribe, then route the transcript")
    subparsers.add_parser("read-aloud", help="Read the currently selected text aloud")
    subparsers.add_parser(
        "listen",
        help="Run push-to-talk dictation and read-aloud hotkeys",
    )

    args = parser.parse_args()
    settings = Settings.from_env()

    if args.command == "capture":
        assistant = build_assistant(settings)
        print(assistant.capture(" ".join(args.text)))
    elif args.command == "ask":
        assistant = build_assistant(settings)
        print(assistant.ask(" ".join(args.question)))
    elif args.command == "text":
        assistant = build_assistant(settings)
        print(assistant.handle_text(" ".join(args.text)))
    elif args.command == "voice-once":
        assistant = build_assistant(settings)
        print(_capture_voice_once(settings, assistant))
    elif args.command == "read-aloud":
        service = build_read_aloud_service(settings)
        try:
            result = service.read_selection()
            print(result.message)
            service.wait()
        finally:
            service.stop()
    elif args.command == "listen":
        _listen(settings)
    else:
        parser.print_help()


def _capture_voice_once(settings: Settings, assistant: ThoughtThreadAssistant) -> str:
    try:
        settings.validate_transcription()
    except ValueError as exc:
        return f"Voice capture disabled: {exc}"
    recorder = AudioRecorder(settings)
    transcriber = TranscriptionService(settings)
    try:
        audio_path = recorder.record_to_wav()
        transcript = transcriber.transcribe(audio_path)
    except Exception as exc:
        return f"Voice capture failed ({type(exc).__name__})."
    finally:
        if "audio_path" in locals():
            audio_path.unlink(missing_ok=True)
    if not transcript:
        return "Voice capture produced no transcript."
    return assistant.handle_text(transcript)


def _listen(settings: Settings) -> None:
    read_aloud = build_read_aloud_service(settings)
    assistant: ThoughtThreadAssistant | None = None
    retention: RetentionService | None = None
    try:
        assistant = build_assistant(settings)
        retention = RetentionService(
            assistant.events,
            assistant.store,
            interval_seconds=settings.retention_cleanup_interval_seconds,
        )
        retention.start()
    except Exception as exc:  # noqa: BLE001 - read-aloud can run without storage
        print(f"Retention cleanup disabled ({type(exc).__name__}).")

    def on_read_aloud() -> None:
        print(read_aloud.activate().message)

    def on_read_aloud_stop() -> None:
        print(read_aloud.stop().message)

    read_aloud_listener = GlobalHotkeyListener(
        {
            settings.read_aloud_hotkey: on_read_aloud,
            settings.read_aloud_stop_hotkey: on_read_aloud_stop,
        }
    )
    dictation_listener: PushToTalkHotkeyListener | None = None
    dictation: DictationService | None = None
    try:
        settings.validate_dictation()
        if assistant is None:
            raise ValueError("local memory storage is unavailable")
        dictation = build_dictation_service(settings, assistant)
        dictation_listener = PushToTalkHotkeyListener(
            settings.hotkey,
            dictation.on_hold_start,
            dictation.on_hold_end,
        )
    except ValueError as exc:
        print(f"Dictation disabled: {exc}")

    enabled = (
        f"push-to-talk dictation ({settings.hotkey}), " if dictation_listener is not None else ""
    )
    print(
        f"Listening for {enabled}read-aloud/pause ({settings.read_aloud_hotkey}), "
        f"and read-aloud stop ({settings.read_aloud_stop_hotkey}). Press Ctrl-C to stop."
    )
    try:
        read_aloud_listener.start()
        if dictation_listener is not None:
            dictation_listener.start()
        if dictation_listener is not None:
            dictation_listener.join()
        else:
            read_aloud_listener.join()
    except KeyboardInterrupt:
        print("Stopping...")
    except Exception as exc:  # noqa: BLE001 - listener boundary must clean up
        print(f"Listener stopped after an error ({type(exc).__name__}).")
    finally:
        if dictation is not None:
            dictation.shutdown()
        if dictation_listener is not None:
            dictation_listener.stop()
        read_aloud_listener.stop()
        if retention is not None:
            retention.stop()
        read_aloud.stop()
        print("Stopped.")


def _settings_with_db(settings: Settings, db_path: Path) -> Settings:
    return replace(settings, memory_db_path=db_path)


def build_read_aloud_service(settings: Settings) -> ReadAloudService:
    clipboard = MacPasteboard()
    selection_reader = SelectionReader(clipboard, PynputCopyCommand())
    speech_player = SaySpeechPlayer(
        voice=settings.speech_voice,
        rate=settings.speech_rate,
    )
    return ReadAloudService(selection_reader, speech_player)


def build_dictation_service(
    settings: Settings,
    assistant: ThoughtThreadAssistant,
) -> DictationService:
    clipboard = MacPasteboard()
    router = ModeRouter(
        MacActiveApplicationDetector(),
        default_mode=settings.default_rewrite_mode,
    )
    projector = EventProjector(
        assistant.store,
        summary_retention_days=settings.dictation_summary_retention_days,
    )
    try:
        projector.reprocess_pending(assistant.events)
    except Exception as exc:  # noqa: BLE001 - enrichment cannot disable dictation
        logging.getLogger(__name__).error(
            "Could not reprocess pending dictation memories (%s).",
            type(exc).__name__,
        )
    return DictationService(
        settings=settings,
        recorder=DictationAudioRecorder(settings),
        transcriber=DictationTranscriptionService(settings),
        rewriter=RewriteService(settings),
        router=router,
        injector=TextInjector(clipboard, PynputPasteCommand()),
        event_store=assistant.events,
        projector=projector,
    )


if __name__ == "__main__":
    main()
