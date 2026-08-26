# Product and Architecture Scope

Status: implemented; interactive acceptance pending

Last updated: 2026-08-25

## Purpose

ThoughtThread is a personal cognitive-continuity assistant. It helps the user
capture, express, consume, and recover active context across computer work.

The unification is justified by a product relationship, not merely duplicated
helper files:

- Personal Wispr expresses an intention by turning speech into inserted text.
- ThoughtThread remembers context and retrieves it later.
- Read-aloud turns selected text into speech so information can be consumed
  through audio.

These are separate capabilities coordinated by one background application.

## Product boundary

### In scope

- Explicit text capture and retrieval.
- Push-to-talk dictation into the focused application.
- Optional application-aware rewriting before insertion.
- Selected-text read-aloud using local macOS speech.
- Structured activity events for actions performed by ThoughtThread.
- Memory projections derived from events for later retrieval.
- Configurable retention and application exclusions.

### Not in the first unified release

- Continuous microphone monitoring.
- Continuous audio recording or stored audio history.
- Wake-word detection.
- Claims that pasted text was sent without direct evidence.
- General screen recording, OCR, or surveillance of computer activity.
- Automatic storage of selected text used by read-aloud.
- Cloud text-to-speech.
- A menu-bar user interface.

## Runtime model

ThoughtThread is always running and ready for explicit user actions. This does
not mean the microphone is always active.

```text
ThoughtThread background process
├── Dictation hotkey
│   └── microphone active only while held
├── Read-aloud hotkey
│   └── speak selected text locally
├── Text/CLI capture
│   └── classify and remember explicit input
└── Retrieval command
    └── query memory projections
```

For the first release, the existing push-to-talk shortcut is reserved for
dictation. Text capture and retrieval remain explicit CLI operations until
additional interaction design is approved.

## Capability boundaries

```text
capabilities/
├── dictation/
│   ├── recording orchestration
│   ├── transcription
│   ├── rewriting
│   └── text insertion
└── read_aloud/
    ├── selected-text acquisition
    └── speech playback

platform/
├── hotkeys
├── clipboard
├── selected text
├── active application
└── macOS speech/audio adapters

events/
├── immutable interaction facts
└── action lifecycle

memory/
├── projections derived from events
└── retrieval and task state
```

Dictation and read-aloud may share platform adapters. Neither capability should
depend directly on SQLite or retrieval logic.

## Event and memory model

Events are the authoritative record of actions observed by ThoughtThread.
Searchable memories are derived projections and reference their source event.

```text
InteractionEvent
      │
      ├── operational history
      │
      └── MemoryEntry(source_event_id)
              └── retrieval
```

An event may include:

- event identifier and timestamp;
- source and intended capability;
- focused application identifier;
- lifecycle stage and cautious action status;
- exact content, when retention permits;
- derived summary and topic metadata;
- failure category without secrets or sensitive exception payloads.

Action statuses must describe evidence accurately. Text automation may report
`injection_reported_success`; it must not infer `message_sent`.

Memory enrichment must not block the user-facing action. A dictation can be
inserted successfully even if summarization or memory projection later fails.

## Read-aloud behavior

The first read-aloud workflow is:

```text
select text
→ invoke dedicated hotkey
→ temporarily copy selection
→ restore prior clipboard
→ speak using local macOS speech
→ pause/resume or stop
```

Selected text is not stored by default. A future explicit "remember this"
action may create an event and memory projection, but normal playback does not.

## Privacy and retention defaults

- Audio is temporary and deleted after processing.
- Read-aloud content is not persisted by default.
- Failed operations do not retain partial audio.
- Exact dictation content and derived summaries have separate retention rules.
- Sensitive applications can be excluded or restricted to metadata-only events.
- No API keys, authorization tokens, or raw sensitive exceptions enter events.
- Exact dictation text expires after 7 days by default.
- Derived activity summaries expire after 30 days by default.
- Applications listed in `DICTATION_EXCLUDED_APPLICATIONS` retain action
  metadata but no transcript, rewritten text, or content summary.
- Stable application names may be persisted; window and document titles are not.
- Derived activity summaries contain application/action context, not verbatim
  dictated text.
- Operational action metadata is retained until the local database is deleted.
- A running listener purges expired content at least once per minute with SQLite
  secure deletion enabled, including when Azure dictation is disabled.

## Architecture principles

1. Explicit user action before microphone or selected-text access.
2. Local processing when it meets the need, particularly for text-to-speech.
3. Graceful degradation: memory enrichment cannot break dictation.
4. Dependency injection at operating-system and network boundaries.
5. Events record evidence, not optimistic interpretations.
6. Capabilities remain independently testable and replaceable.
7. No new persistent data without an explicit retention rule.

## Deferred decisions

- Whether summarization is local, Azure-backed, or selectable.
- Whether a future menu-bar UI replaces or supplements hotkeys.
- Whether continuous listening is ever desirable.

These decisions are not blockers for baseline tests and shared platform
interfaces. They must be resolved before their affected feature is released.
