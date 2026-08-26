# macOS Acceptance Run

Status: automated, CI, and live Azure validation complete; interactive
validation is blocked until the OpenCode host restarts with the newly granted
Accessibility permission

Branch: `feature/unified-voice`

Automated baseline: 111 tests passing

This run sheet records the desktop checks that unit and integration tests cannot
prove. Complete it before approving a merge into the default branch.

## Test environment

| Field | Value |
|---|---|
| Date | 2026-08-26 |
| macOS version | 15.4 (24E248), arm64 |
| Python version | 3.12.3 |
| ThoughtThread commit | `4efc9b9` |
| Terminal application | OpenCode host / Python 3.12 (Accessibility restart pending) |
| Input device | MacBook Pro Microphone |
| Output device | MacBook Pro Speakers |

## Current checkpoint

Resumed on 2026-08-26:

- Azure AD browser authentication was refreshed. Value-free token probes pass
  for Azure Resource Manager and Cognitive Services.
- Azure subscription **Visual Studio Enterprise Subscription - MPN**, resource
  group **allofmines-core**, and Azure OpenAI account
  **allofmines-azure-gpt** are used for acceptance.
- A `whisper` deployment now runs model `whisper` version `001` with Standard
  capacity 1 in West Europe. Its current retirement date is 2026-12-15.
- A `gpt-4.1-mini` deployment now runs model `gpt-4.1-mini` version
  `2025-04-14` with GlobalStandard capacity 1. Its current retirement date is
  2027-04-14.
- The ignored local `.env` contains the non-secret endpoint, deployment names,
  and `USE_AZURE_AD_AUTH=true`. It contains no API key.
- Live service probes pass: Azure rewrote a disposable test sentence and
  transcribed synthetic local audio as `Thought Thread Acceptance Test`.
- Python 3.12 was added and enabled in macOS Accessibility settings. A fresh
  `AXIsProcessTrusted` probe still returned `not_trusted`, confirming that the
  OpenCode host must be fully restarted once more.
- No `thoughtthread listen` process is running, and no physical acceptance row
  has been marked as passing.

After restarting, first run this value-free permission probe:

```bash
uv run python -c 'from ApplicationServices import AXIsProcessTrusted; print("accessibility=" + ("trusted" if AXIsProcessTrusted() else "not_trusted"))'
```

If it reports `trusted`, start the disposable acceptance listener and continue
with the pending rows below:

```bash
MEMORY_DB_PATH=/tmp/thoughtthread-acceptance.sqlite3 \
  uv run thoughtthread listen
```

## Previous restart handoff

Last updated on 2026-08-25:

- Draft PR: <https://github.com/Nini0la/ThoughtThread/pull/1>
- Release code under acceptance is `7cf54cb`; the branch was clean and pushed
  before this handoff note was added.
- GitHub test jobs pass on Python 3.11 and 3.12. Local tests, Ruff, locked
  dependency validation, package builds, package installation, and CLI smoke
  checks also pass.
- A value-free configuration probe found that `AZURE_OPENAI_ENDPOINT` and Azure
  authentication were not configured. No `.env` file existed.
- Starting the listener reached macOS but reported: `This process is not
  trusted! Input event monitoring will not be possible until it is added to
  accessibility clients.`
- The attempted listener was stopped, and no `thoughtthread listen` process was
  left running.
- No human-observed row below has been marked as passing.

After restarting the OpenCode host:

1. Confirm Accessibility remains enabled for the host application and Python in
   **System Settings > Privacy & Security > Accessibility**.
2. Create the ignored local configuration with `cp .env.example .env`, then
   replace placeholders locally. Never put credentials in this document, a
   commit, a PR, or command output.
3. Configure API-key authentication with the following variable names:

   ```dotenv
   AZURE_OPENAI_ENDPOINT=https://your-resource.openai.azure.com/
   AZURE_OPENAI_API_KEY=your-local-secret
   AZURE_OPENAI_API_VERSION=2024-06-01
   WHISPER_DEPLOYMENT_NAME=your-whisper-deployment
   GPT_DEPLOYMENT_NAME=your-chat-deployment
   ```

   Alternatively, omit `AZURE_OPENAI_API_KEY`, set `USE_AZURE_AD_AUTH=true`,
   and ensure `DefaultAzureCredential` can obtain a local identity token, such
   as through an authenticated Azure CLI session.
4. Verify configuration without printing values:

   ```bash
   uv run python -c 'from dotenv import load_dotenv; from src.config import Settings; load_dotenv(); s=Settings.from_env(); print("endpoint:", "set" if s.azure_openai_endpoint else "missing"); print("auth:", "set" if (s.azure_openai_api_key or s.use_azure_ad_auth) else "missing")'
   ```

5. Run `MEMORY_DB_PATH=/tmp/thoughtthread-acceptance.sqlite3 uv run
   thoughtthread listen` and complete every pending row below. Record only
   directly observed results.
6. Fill in the terminal application and sign-off fields, commit the completed
   run sheet, push it to PR #1, and mark the PR ready only when the release
   requirements at the end of this document are satisfied.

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
