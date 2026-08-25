# Test and Acceptance Plan

Status: automated gates passing; interactive acceptance pending

Last updated: 2026-08-25

## Objective

Provide enough evidence to merge Personal Wispr into ThoughtThread without
regressing text memory, dictation reliability, clipboard safety, privacy, or
macOS usability.

## Current baseline

### ThoughtThread

- One hundred and eleven pytest tests currently pass on the integration branch.
- Coverage includes the original text MVP, events, database migration,
  projections, read-aloud orchestration, dictation orchestration, audio
  lifecycle, retries, routing, hotkeys, and failure paths.
- Live microphone, Azure, focused-application insertion, and audible macOS
  playback remain manual acceptance items.

### Personal Wispr

- Twenty-five characterization tests pass on `integration-prep`.
- The tests establish the dictation behavior that must survive the migration.
- No configured continuous integration.

## Test layers

### Unit tests

Run without network, microphone, macOS permissions, or a real clipboard.

| Area | Required behavior |
|---|---|
| Configuration | defaults, environment parsing, validation, legacy aliases |
| Hotkeys | parsing, press/release state, duplicate events, listener cleanup |
| Audio | start/stop, empty capture, stream error, temporary-file cleanup |
| Azure client | key auth, identity auth, missing configuration |
| Transcription | success, empty response, retryable errors, terminal failure |
| Rewrite routing | application mapping, default mode, unsupported mode |
| Rewriting | success, disabled mode, timeout, raw fallback |
| Clipboard | snapshot, restore, empty values, exception safety |
| Injection | correct keystroke request, failure reporting, no false sent state |
| Classification | supported types, ambiguous and empty input |
| Memory store | persistence, ordering, state changes, malformed metadata |
| Events | append, lifecycle, validation, redaction, idempotency |
| Projections | event linkage, summary fallback, duplicate prevention |
| Read-aloud | empty selection, playback state, stop, replacement, failure |

### Integration tests

Use fake boundaries and a temporary SQLite database.

1. Dictation success:
   fake audio produces a WAV, transcription returns text, rewrite succeeds,
   insertion is reported successful, clipboard is restored, the event is saved,
   a memory projection is created, and audio is deleted.
2. Rewrite failure:
   raw transcript is inserted, failure detail is recorded safely, and the
   workflow completes.
3. Transcription failure:
   no injection occurs, no transcript is retained, the failure stage is
   recorded, and audio is deleted.
4. Injection failure:
   clipboard is restored, the event does not claim completion, and enrichment
   cannot convert the outcome to success.
5. Projection failure:
   insertion remains successful and the event can be reprocessed later.
6. Read-aloud success:
   selected text is spoken, clipboard is restored, and no content is persisted.
7. Read-aloud failure:
   permission or playback failure leaves the clipboard intact and the
   background listener remains alive.
8. Existing text MVP:
   all original capture, retrieval, reminder, and task scenarios remain green.
9. Database migration:
   a pre-integration database opens, retains existing entries, and accepts new
   linked events without duplication.

### CLI tests

- Help and invalid-command behavior.
- Existing `capture`, `ask`, `text`, `voice-once`, and `listen` compatibility.
- New read-aloud command behavior.
- Missing configuration and permission errors.
- Clean interrupt and shutdown.

### Manual macOS acceptance

| Scenario | Expected result |
|---|---|
| Microphone permission granted | Push-to-talk records only while held |
| Microphone permission denied | Clear error; listener remains running |
| Accessibility permission denied | No crash or false insertion success |
| Dictate into a text editor | Rewritten text appears once |
| Dictate into browser input | Text appears and clipboard is restored |
| Dictate into chat application | Correct rewrite mode is selected |
| Rapid repeated hotkey use | No overlapping or abandoned recording |
| Network unavailable | Audio is deleted; no insertion occurs |
| Rewrite service unavailable | Raw transcript is inserted |
| Select text in browser | Read-aloud speaks the selection |
| Select text in editor/document | Read-aloud speaks the selection |
| No selected text | Clear non-destructive response |
| Pause, resume, and stop | Playback state follows the command |
| Existing clipboard content | Value remains unchanged after either capability |
| Quit during processing | Resources are cleaned and database remains valid |

The exact application list may change, but validation must include at least one
browser, one editor, and one document or chat application.

## Privacy and security checks

- Temporary audio is removed on every terminal path.
- Audio is never inserted into SQLite.
- API keys and bearer tokens never appear in logs, events, or exceptions.
- Read-aloud content is not persisted by default.
- Excluded applications follow their configured storage policy.
- Exact text and summaries obey distinct retention settings.
- Operational failures retain categories rather than raw sensitive payloads.

## Continuous integration

CI should:

- install locked development dependencies;
- run platform-independent tests;
- run linting or static checks once configured;
- fail on test failures;
- avoid live Azure calls and macOS permission requirements.

macOS automation may be added later, but it does not replace the manual
permission and focused-application acceptance matrix.

## Release gates

The unified release is eligible for approval only when:

1. Existing ThoughtThread tests remain green.
2. Personal Wispr characterization tests pass from their final ThoughtThread
   locations.
3. All critical integration workflows pass.
4. The database migration is verified against a pre-integration fixture.
5. No known critical clipboard, audio-cleanup, secret-retention, or false-action
   reporting defect remains.
6. The manual macOS matrix is completed and recorded.
7. Documentation describes the tested behavior and configuration accurately.

## Out-of-scope tests

The first release does not require tests for continuous listening, wake words,
stored audio, OCR, a menu-bar UI, cloud text-to-speech, or cross-device sync.
