from datetime import UTC, datetime
from uuid import uuid4

from cybertrace_contracts.agents import Turn

from cybertrace.domains.conversations.context import RECENT_ENTRIES, build_turns, window
from cybertrace.domains.conversations.history import Entry, said


def test_edit_across_summary_boundary_keeps_all_recent_turns() -> None:
    now = datetime.now(UTC)
    entries = [
        Entry(uuid4(), None, uuid4(), "message_received", "inbound", "participant", now, True, None)
        for _ in range(RECENT_ENTRIES + 1)
    ]
    entries[-1] = Entry(
        uuid4(),
        entries[0].turn_id,
        uuid4(),
        "message_edited",
        "inbound",
        "participant",
        now,
        True,
        None,
    )
    visible = [
        Turn(event_id=entry.event_id, speaker_role="participant", at=now, text=f"Turn {i}")
        for i, entry in enumerate(said(entries))
    ]
    _, recent = build_turns(window(entries), visible)
    assert [turn.event_id for turn in recent] == [entry.event_id for entry in entries[1:]]
