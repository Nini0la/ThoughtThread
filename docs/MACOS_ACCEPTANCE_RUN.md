# macOS Acceptance Run

Status: automated preflight complete; interactive validation pending

Branch: `feature/unified-voice`

Automated baseline: 111 tests passing

This run sheet records the desktop checks that unit and integration tests cannot
prove. Complete it before approving a merge into the default branch.

## Test environment

| Field | Value |
|---|---|
| Date | 2026-08-25 |
| macOS version | 15.4 (24E248), arm64 |
| Python version | 3.12.3 |
| ThoughtThread commit | |
| Terminal application | |
| Input device | MacBook Pro Microphone |
| Output device | MacBook Pro Speakers |

## Preflight

```bash
uv sync --extra dev --locked
uv run pytest -q
uv run ruff check .
cp .env.example .env
```

Populate the Azure settings in `.env`, then grant the terminal application:

- Microphone permission;
- Accessibility permission.

Start the background process:

```bash
uv run thoughtthread listen
```

Safe preflight completed on 2026-08-25: locked dependencies resolved, installed
dependencies were compatible, all 111 tests passed, Ruff passed, the CLI and
SQLite restart-persistence probes passed, and required macOS platform APIs were
available. Azure credentials were not configured, so live dictation and all
human-observed desktop checks remain pending.

## Read-aloud

| Check | Result | Notes |
|---|---|---|
| Select text in a browser and invoke read-aloud | Pending | |
| Select text in an editor and invoke read-aloud | Pending | |
| Select text in a document or chat app | Pending | |
| Invoke with no selection | Pending | |
| Pause and resume with the read-aloud hotkey | Pending | |
| Stop with the stop hotkey | Pending | |
| Existing plain-text clipboard survives | Pending | |
| Existing rich/image clipboard survives | Pending | |
| Selected text is absent from SQLite afterward | Pending | |
| Audible voice and configured speech rate are acceptable | Pending | |

## Push-to-talk dictation

| Check | Result | Notes |
|---|---|---|
| Microphone activates when the hotkey is held | Pending | |
| Recording stops when the hotkey is released | Pending | |
| Text is inserted once into a text editor | Pending | |
| Text is inserted once into a browser input | Pending | |
| Chat application selects casual rewrite mode | Pending | |
| Email application selects email rewrite mode | Pending | |
| Code editor selects technical rewrite mode | Pending | |
| Unknown application uses the configured default mode | Pending | |
| Existing plain-text clipboard survives | Pending | |
| Existing rich/image clipboard survives | Pending | |
| Temporary audio is removed | Pending | |
| Successful insertion creates an event and memory projection | Pending | |
| Stored action says insertion succeeded, not message sent | Pending | |

## Failure and interruption

| Check | Result | Notes |
|---|---|---|
| Microphone permission denied produces a non-crashing error | Pending | |
| Accessibility permission denied does not claim insertion success | Pending | |
| Network unavailable removes temporary audio | Pending | |
| Rewrite unavailable inserts the raw transcript | Pending | |
| Rapid repeated hotkey use does not leave recording active | Pending | |
| Ctrl-C stops all hotkey listeners and speech playback | Pending | |
| Restart preserves prior memory and event records | Pending | |

## Storage inspection

Use a disposable database for acceptance when possible:

```bash
MEMORY_DB_PATH=/tmp/thoughtthread-acceptance.sqlite3 \
  uv run thoughtthread listen
```

After dictation, inspect only structural fields unless exact-text retention is
being deliberately reviewed:

```bash
sqlite3 /tmp/thoughtthread-acceptance.sqlite3 \
  "select capability, stage, outcome, application from events order by id;"

sqlite3 /tmp/thoughtthread-acceptance.sqlite3 \
  "select entry_type, source_event_id from entries order by id;"
```

Read-aloud must not add an event or memory entry under the current product
decision.

## Sign-off

Release acceptance requires:

- all critical dictation and clipboard checks passing;
- all read-aloud start/stop/restore checks passing;
- no false `message_sent` state;
- no retained audio;
- documented disposition for any failed non-critical check.

Accepted by:

Date:

Commit:
