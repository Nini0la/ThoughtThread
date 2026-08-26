# ThoughtThread

A macOS-first assistant for short-term cognitive continuity. It captures thoughts, tasks, reminders, questions, and current context, then answers lightweight retrieval questions from recent local memory.

The core assistant combines explicit memory capture, push-to-talk dictation, and
local selected-text read-aloud. Dictation actions create structured events and
linked memory projections without claiming that inserted text was sent.

## Status

Implemented on `feature/unified-voice`:

- capture text into SQLite
- classify entries as `TASK`, `CONTEXT`, `REMINDER`, `QUESTION`, or `NOTE`
- retrieve by recency, keyword, entry type, and open/done status
- mark the most recent open task done
- immutable interaction events and linked memory projections
- hold-to-record dictation with Azure OpenAI Whisper
- application-aware rewriting with raw-transcript fallback
- clipboard-safe insertion into the focused application
- local macOS selected-text read-aloud with pause/resume and stop
- bounded exact-text and summary retention with metadata-only app exclusions

## Setup

Install dependencies with `uv`:

```bash
uv sync --extra dev
```

Create local configuration:

```bash
cp .env.example .env
```

## Azure OpenAI Configuration

Set these values in `.env`:

```bash
AZURE_OPENAI_ENDPOINT=https://your-resource.openai.azure.com/
AZURE_OPENAI_API_KEY=your-api-key
AZURE_OPENAI_API_VERSION=2024-06-01
WHISPER_DEPLOYMENT_NAME=whisper
GPT_DEPLOYMENT_NAME=gpt-4o-mini
AZURE_REQUEST_TIMEOUT_SECONDS=30
```

`AZURE_OPENAI_API_KEY` is optional if your local Azure identity has access to
the Azure OpenAI resource. Set `USE_AZURE_AD_AUTH=true` to use
`DefaultAzureCredential`.

Dictation exact text is retained locally for 7 days by default. Retrievable
activity summaries are retained for 30 days. Configure metadata-only
applications with a comma-separated list:

```bash
DICTATION_EXACT_RETENTION_DAYS=7
DICTATION_SUMMARY_RETENTION_DAYS=30
DICTATION_EXCLUDED_APPLICATIONS=1Password,Private Notes
```

Excluded applications still record that dictation was used, but no transcript,
rewritten text, or content summary is stored. Set exact-text retention to `0`
to use metadata-only events for every application. While the listener runs,
expired content is securely purged from SQLite at least once per minute.

## macOS Permissions

Voice mode needs:

- Microphone permission for the terminal app you run from
- Accessibility permission for global hotkeys through `pynput`

Grant these in System Settings:

- Privacy & Security > Microphone
- Privacy & Security > Accessibility

## Run

Capture text:

```bash
uv run thoughtthread capture "I need to reply to Bola before 6"
```

Ask a retrieval question:

```bash
uv run thoughtthread ask "What was I doing?"
```

Let the router decide whether text is capture or retrieval:

```bash
uv run thoughtthread text "What did I say about email?"
```

Record once and route the transcript as explicit memory input:

```bash
uv run thoughtthread voice-once
```

`voice-once` is an explicit remember-this action, so its resulting memory is not
subject to dictation activity retention or application exclusions.

Run the hotkey listener:

```bash
uv run thoughtthread listen
```

The background listener supports push-to-talk dictation and local selected-text
read-aloud:

- Hold `Ctrl-Shift-Space`: dictate into the focused application
- `Ctrl-Shift-R`: read the selected text, then pause/resume playback
- `Ctrl-Shift-X`: stop read-aloud playback

Read the current selection once without starting the listener:

```bash
uv run thoughtthread read-aloud
```

Read-aloud uses the local macOS `say` service. Selected text is copied
temporarily, the full macOS pasteboard is restored, and the selected content is
not stored in ThoughtThread.

Dictation uses Azure OpenAI Whisper, optionally rewrites for the focused
application, inserts text through the pasteboard, and restores the previous
pasteboard contents. A successful insertion creates a ThoughtThread activity
event and a linked memory projection. It does not claim that a message was sent.
The focused application is checked again before insertion; a focus change
aborts the paste rather than inserting into a different application.
If Azure dictation configuration is absent, `listen` keeps read-aloud enabled
and reports that dictation is disabled.

Change the voice hotkey with:

```bash
HOTKEY="<cmd>+<shift>+space"
```

The read-aloud hotkeys and optional voice settings use:

```bash
READ_ALOUD_HOTKEY="<ctrl>+<shift>+r"
READ_ALOUD_STOP_HOTKEY="<ctrl>+<shift>+x"
SPEECH_VOICE="Samantha"
SPEECH_RATE=190
```

## Supported Queries

Examples:

- `What was I doing?`
- `What should I be doing?`
- `What was due?`
- `What did I say about email?`
- `Show recent tasks`
- `Mark last task done`

## Local Storage

SQLite is used for the MVP. By default the database is stored at:

```text
.thoughtthread/memory.sqlite3
```

The `entries` table contains:

- `id`
- `created_at`
- `raw_transcript`
- `cleaned_text`
- `entry_type`
- `status`
- `due_at`
- `tags`
- `metadata_json`
- `source_event_id`
- `retention_until`

Status values are `open`, `done`, and `archived`.

Push-to-talk event content expires after 7 days, and content-free activity
projections expire after 30 days. Operational action metadata is retained until
the local database is deleted so event outcomes remain auditable.

## Tests

```bash
uv run pytest
```

The platform-independent suite covers text memory, retention, events,
projections, audio lifecycle, hotkeys, Azure failure handling, app routing,
clipboard restoration, dictation orchestration, and read-aloud behavior.

## Future Features

- semantic search
- embeddings
- Apple Reminders integration
- Todoist/Notion integration
- menu bar UI
- spoken responses
- proactive nudging/check-ins
- transient context summarization
