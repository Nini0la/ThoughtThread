# Implementation Plan

Status: release candidate; interactive acceptance pending

Last updated: 2026-08-25

## Desired first-release outcome

The unified application preserves ThoughtThread's text memory MVP, adds local
selected-text read-aloud, and absorbs Personal Wispr's push-to-talk dictation.

The primary dictation acceptance flow is:

```text
hold hotkey
→ capture temporary audio
→ transcribe
→ detect focused application
→ rewrite when enabled
→ attempt text insertion
→ restore clipboard
→ record an accurately labelled event
→ derive a retrievable memory projection
→ delete temporary audio
```

## Status

| Phase | Description | Status |
|---|---|---|
| 0 | Audit and planning artifacts | Complete |
| 1 | Repository protection and clean baseline | Complete |
| 2 | Personal Wispr characterization tests | Complete: 25 passing |
| 3 | Shared macOS platform adapters | Complete: automated |
| 4 | Selected-text read-aloud vertical slice | Complete: automated; manual validation pending |
| 5 | Canonical events and memory projections | Complete: automated |
| 6 | Incremental dictation port | Complete: automated |
| 7 | Integration and macOS acceptance testing | In progress: 111 tests passing; manual validation pending |
| 8 | Documentation and GitHub cutover | Documentation complete; pull request pending |

## Phase 1: Protect the repositories

### Work

- Confirm both working trees and identify pre-existing untracked changes.
- Add local `pre-unification` tags at the current commits.
- Create `integration-prep` in Personal Wispr.
- Create `feature/unified-voice` in ThoughtThread.
- Do not push tags, branches, or changes without explicit approval.
- Do not merge unrelated Git histories. The archived Personal Wispr repository
  remains the authoritative source for its original history.

### Exit criteria

- Existing commits are recoverable by tag.
- All work occurs outside both default branches.
- ThoughtThread's existing eight tests pass unchanged.

## Phase 2: Characterize Personal Wispr

### Work

Introduce the smallest dependency seams required to test current behavior
without a microphone, Azure, accessibility control, or a live clipboard.

Add tests for:

- hotkey parsing and hold/release transitions;
- recording start, stop, duplicate callbacks, and cleanup;
- Azure key and identity authentication selection;
- transcription retries, empty results, and terminal failure;
- active-application rewrite-mode routing;
- rewrite success and raw-transcript fallback;
- clipboard restoration after success and failure;
- dictation orchestration and temporary-file deletion.

### Constraint

This phase characterizes existing behavior. It must not redesign the product or
change externally observable workflows.

### Exit criteria

- Core behavior runs under pytest using fakes or mocks.
- No automated test requires macOS permissions, a microphone, or network access.
- Known bugs discovered by characterization are documented separately rather
  than silently encoded as desired behavior.

## Phase 3: Add shared platform adapters

### Work

Create narrow interfaces and macOS implementations for:

- global hotkeys;
- selected-text acquisition;
- clipboard snapshot, replacement, and restoration;
- focused-application identification;
- keyboard-driven text insertion;
- local speech playback.

These adapters support dependency injection. Capabilities use interfaces rather
than importing operating-system libraries directly.

### Exit criteria

- Fake implementations support automated tests.
- Clipboard restoration is guaranteed through success and failure paths.
- Platform modules have no dependency on memory storage.

## Phase 4: Deliver read-aloud

### Work

- Acquire selected text through the platform adapter.
- Speak it using local macOS speech.
- Support start, pause/resume, stop, and replacement of current playback.
- Restore the previous clipboard value.
- Report empty selection and permission failures without crashing the listener.
- Do not persist selected text or create memory by default.

### Exit criteria

- Automated orchestration tests pass using fake selection and speech adapters.
- Manual selection-to-speech works in at least a browser, text editor, and
  document application.
- Clipboard contents are unchanged after playback begins.

## Phase 5: Introduce canonical events

### Work

- Add an append-oriented interaction event model and SQLite schema migration.
- Link memory entries to events with an optional `source_event_id`.
- Separate operational event status from task/reminder status.
- Add a projection service that can create retrievable summaries from events.
- Make enrichment asynchronous or post-action so it cannot delay insertion.
- Add retention hooks without enabling destructive cleanup until policy is
  approved and tested.

### Exit criteria

- Existing databases migrate without losing entries.
- Existing text capture and retrieval continue to pass.
- Reprocessing an event does not create duplicate memory projections.
- A projection failure does not change the recorded outcome of the user action.

## Phase 6: Port dictation incrementally

### Port order

1. Configuration and Azure client construction.
2. Audio capture and temporary-file lifecycle.
3. Transcription and retry behavior.
4. Active-application routing and rewriting.
5. Clipboard-safe text insertion.
6. Push-to-talk orchestration.
7. Event persistence and memory projection.

Each component is moved in a dedicated commit with its tests. Source commits
from Personal Wispr are referenced in commit messages. The original repository
is not rewritten.

### Exit criteria

- Personal Wispr's characterized behavior passes from ThoughtThread.
- The microphone is active only during explicit push-to-talk capture.
- Text insertion succeeds even when enrichment is unavailable.
- Failures record accurate stages without retaining audio or secrets.

## Phase 7: Validate the integrated application

- Run all unit and integration tests described in the test plan.
- Complete the macOS manual acceptance matrix.
- Exercise offline, timeout, permission-denied, and interruption paths.
- Confirm documentation matches actual commands and environment variables.
- Review the working-tree diff for generated files and accidental secrets.

### Release gate

No cutover occurs unless all automated release-gate tests pass and every
critical manual scenario is signed off.

## Phase 8: Cut over

This phase requires separate explicit approval because it changes GitHub state.

- Merge the approved integration branch into ThoughtThread's default branch.
- Push tags and updated documentation.
- Add a deprecation notice to Personal Wispr.
- Keep Personal Wispr available during an observation period.
- Archive Personal Wispr only after the unified application is usable.

## Rollback strategy

- Tags preserve both pre-integration commits.
- Default branches remain unchanged until release approval.
- Personal Wispr remains runnable throughout integration.
- Event schema migrations are additive during the first release.
- Read-aloud remains available when Azure configuration disables dictation, and
  each capability can be invoked independently from the CLI.

## Explicitly deferred work

- Continuous listening or wake words.
- Stored audio.
- Menu-bar UI.
- Cloud text-to-speech.
- Automatic observation of message-send events.
- OCR and full-screen reading.
- Cross-device synchronization.
