from __future__ import annotations

import pytest
import sqlite3

from src.main import ThoughtThreadAssistant
from src.memory_store import MemoryStore, NewMemoryEntry
from src.query_router import QueryRouter


def make_assistant(tmp_path):
    return ThoughtThreadAssistant(MemoryStore(tmp_path / "memory.sqlite3"))


def test_user_can_create_tasks_and_context_entries_from_text(tmp_path):
    assistant = make_assistant(tmp_path)

    task_response = assistant.capture("I need to reply to Bola before 6")
    context_response = assistant.capture("I'm currently debugging Azure auth")

    assert "Captured [TASK]" in task_response
    assert "Captured [CONTEXT]" in context_response
    events = assistant.events.recent()
    assert len(events) == 2
    assert all(event.capability == "memory" for event in events)


def test_empty_normalized_capture_is_rejected_before_persistence(tmp_path):
    assistant = make_assistant(tmp_path)

    with pytest.raises(ValueError, match="Capture text cannot be empty"):
        assistant.handle_text("  \n\t  ")

    assert assistant.store.recent_entries() == []
    assert assistant.events.recent() == []


def test_user_can_retrieve_recent_context(tmp_path):
    assistant = make_assistant(tmp_path)
    assistant.capture("I'm currently debugging Azure auth")

    answer = assistant.ask("What was I doing?")

    assert "debugging Azure auth" in answer


def test_user_can_retrieve_open_tasks_and_reminders(tmp_path):
    assistant = make_assistant(tmp_path)
    assistant.capture("I need to send that invoice tonight")
    assistant.capture("Need to check my email for the invoice")

    answer = assistant.ask("What should I be doing?")

    assert "send that invoice" in answer
    assert "check my email" in answer


def test_user_can_retrieve_due_items(tmp_path):
    assistant = make_assistant(tmp_path)
    assistant.capture("I need to send that invoice tonight")

    answer = assistant.ask("What was due?")

    assert "send that invoice" in answer
    assert "tonight" in answer


def test_user_can_query_for_past_mentions_of_keywords(tmp_path):
    assistant = make_assistant(tmp_path)
    assistant.capture("Need to check my email for the invoice")
    assistant.capture("I'm currently debugging Azure auth")

    answer = assistant.ask("What did I say about email?")

    assert "check my email" in answer
    assert "Azure auth" not in answer


def test_user_can_mark_tasks_done(tmp_path):
    assistant = make_assistant(tmp_path)
    assistant.capture("I need to send that invoice tonight")

    done_answer = assistant.ask("Mark last task done")
    task_answer = assistant.ask("Show recent tasks")

    assert "Marked done" in done_answer
    assert "do not see any open tasks" in task_answer


def test_list_queries_filter_by_requested_type_and_open_reminder_status(tmp_path):
    assistant = make_assistant(tmp_path)
    assistant.capture("Need to check my email for the invoice")
    assistant.capture("Bola prefers morning meetings")
    assistant.capture("I'm currently debugging Azure auth")
    assistant.capture("I need to send the status report")
    assistant.store.add_entry(
        NewMemoryEntry(
            raw_transcript="Old reminder that is already done",
            cleaned_text="Old reminder that is already done",
            entry_type="REMINDER",
            status="done",
        )
    )

    reminder_answer = assistant.handle_text("List reminders")
    note_answer = assistant.handle_text("List notes")
    context_answer = assistant.handle_text("List context")

    assert "check my email" in reminder_answer
    assert "Old reminder" not in reminder_answer
    assert "morning meetings" not in reminder_answer
    assert "morning meetings" in note_answer
    assert "debugging Azure auth" not in note_answer
    assert "debugging Azure auth" in context_answer
    assert "status report" not in context_answer


def test_voice_transcript_uses_same_routing_pipeline(tmp_path):
    assistant = make_assistant(tmp_path)

    capture_answer = assistant.handle_text("I'm currently debugging Azure auth")
    retrieval_answer = assistant.handle_text("What was I doing?")

    assert "Captured [CONTEXT]" in capture_answer
    assert "debugging Azure auth" in retrieval_answer


def test_router_distinguishes_capture_from_retrieval():
    router = QueryRouter()

    assert router.route("What did I say about email?").intent == "retrieval"
    assert router.route("List reminders").intent == "retrieval"
    assert router.route("List notes").intent == "retrieval"
    assert router.route("List context").intent == "retrieval"
    assert router.route("I need to send that invoice tonight.").intent == "capture"


def test_malformed_legacy_metadata_does_not_break_retrieval(tmp_path):
    store = MemoryStore(tmp_path / "memory.sqlite3")
    entry = store.add_entry(
        NewMemoryEntry(
            raw_transcript="legacy note",
            cleaned_text="legacy note",
            entry_type="NOTE",
        )
    )
    with sqlite3.connect(store.db_path) as conn:
        conn.execute(
            "UPDATE entries SET tags = ?, metadata_json = ? WHERE id = ?",
            ("not-json", "[not-json", entry.id),
        )

    reloaded = store.get_entry(entry.id)

    assert reloaded is not None
    assert reloaded.tags == []
    assert reloaded.metadata_json == {}


def test_memory_store_redacts_credentials_from_derived_fields(tmp_path):
    store = MemoryStore(tmp_path / "memory.sqlite3")

    entry = store.add_entry(
        NewMemoryEntry(
            raw_transcript="client_secret=ACCEPTANCE_SECRET_SENTINEL",
            cleaned_text="access_token=ACCEPTANCE_SECRET_SENTINEL",
            entry_type="NOTE",
            due_at="authorization is Bearer ACCEPTANCE_SECRET_SENTINEL",
            tags=["Bearer ACCEPTANCE_SECRET_SENTINEL"],
            metadata_json={"safe": "api key: ACCEPTANCE_SECRET_SENTINEL"},
        )
    )

    assert "ACCEPTANCE_SECRET_SENTINEL" not in str(entry)
