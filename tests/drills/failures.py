"""Failure drills. Each breaks something while messages arrive, repairs it, and then checks that no
message was lost or doubled, no job or send is stuck and the evidence chain is clean.

Run: make drills
"""

import os
import time
from contextlib import suppress

import httpx
import psycopg

from cybertrace.db.logins import Database
from tests.conftest import docker, wait_until_ready
from tests.drills.stack import (
    PROCESSES,
    Chat,
    Investigator,
    investigator,
    say,
    stack,
    wait_for,
)

BUSY = (
    "SELECT count(*) FROM work.jobs WHERE status IN ('QUEUED','LEASED','RUNNING','RETRY_WAIT')",
    "SELECT count(*) FROM chat.dispatches WHERE status IN ('QUEUED','SUBMITTING')",
)
GAVE_UP = "SELECT count(*) FROM work.jobs WHERE status IN ('FAILED','DEAD_LETTER')"
OUTBOX = "SELECT count(*) FROM transport.outbox WHERE state <> 'delivered'"
RECEIVED = "SELECT count(*) FROM capture.events WHERE direction = 'inbound'"
ARRIVED = "SELECT count(*) FROM work.inbox WHERE kind = 'message_received'"
TWICE = (
    "SELECT count(*) FROM (SELECT connection_id, provider_message_ref FROM capture.events"
    " WHERE kind = 'message_received' GROUP BY 1, 2 HAVING count(*) > 1) twice"
)


def settle(me: Investigator, messages: int) -> None:
    """Everything that was accepted arrives once, and nothing is left to do."""
    running = me.stack
    wait_for(lambda: running.count(OUTBOX, Database.EVIDENCE) == 0, "the relay catches up", 180)
    wait_for(lambda: running.count(ARRIVED) == messages, f"{messages} messages arrive", 180)
    wait_for(lambda: all(running.count(query) == 0 for query in BUSY), "nothing is stuck", 400)
    assert running.count(GAVE_UP) == 0, "a job ran out of retries"
    assert running.count(RECEIVED, Database.EVIDENCE) == messages, "evidence count"
    assert running.count(TWICE, Database.EVIDENCE) == 0, "a message was stored twice"
    unsealed = (
        "SELECT count(*) FROM capture.events e WHERE NOT EXISTS (SELECT 1 FROM capture.manifest m"
        " WHERE m.item_kind = 'event' AND m.item_id = e.event_id)"
    )
    wait_for(lambda: running.count(unsealed, Database.EVIDENCE) == 0, "everything is sealed", 60)
    problems = "SELECT count(*) FROM capture.verify_manifest()"
    assert running.count(problems, Database.EVIDENCE) == 0, "the chain is not clean"
    running.check_alive()


def deliver(me: Investigator, chat: Chat, number: int) -> None:
    """As a platform does it: send again until it is accepted."""

    def accepted() -> bool:
        with suppress(httpx.HTTPError):
            return me.inbound(chat, f"message {number} about the job", number) == 200
        return False

    wait_for(accepted, f"message {number} is accepted", 180)


def kill_each_process(me: Investigator, chat: Chat, sent: int) -> int:
    running = me.stack
    for name in PROCESSES:
        running.kill(name)
        for _ in range(2):
            sent += 1
            if name != "capture":
                deliver(me, chat, sent)
        running.start(name)
        if name == "capture":
            deliver(me, chat, sent - 1)
            deliver(me, chat, sent)
        deliver(me, chat, sent)  # The platform delivers one again.
        settle(me, sent)
        say(f"PASS  {name} killed and started again: {sent} messages, each once")
    return sent


def stop_postgres(me: Investigator, chat: Chat, sent: int) -> int:
    running = me.stack
    docker("stop", running.server.container)
    sent += 1
    with suppress(httpx.HTTPError):
        assert me.inbound(chat, "during the outage", sent) != 200, "accepted without a database"
    time.sleep(5)
    docker("start", running.server.container)
    wait_until_ready(running.server)
    deliver(me, chat, sent)
    settle(me, sent)
    say("PASS  PostgreSQL stopped and started: refused meanwhile, nothing lost, all processes up")
    return sent


def model_offline(me: Investigator, chat: Chat, sent: int) -> int:
    running = me.stack
    running.kill("gateway")
    sent += 1
    deliver(me, chat, sent)
    waiting = "SELECT count(*) FROM work.jobs WHERE status = 'RETRY_WAIT'"
    wait_for(lambda: running.count(waiting) > 0, "the job waits for the model", 120)
    running.start("gateway")
    settle(me, sent)
    say("PASS  model offline: the message was kept, the job retried and finished")
    return sent


def checkpoint_unwritable(me: Investigator, chat: Chat, sent: int) -> int:
    """The checkpoint disk refuses writes. The last checkpoint stays whole and sealing goes on."""
    folder = me.stack.folder / "checkpoint"
    before = (folder / "checkpoint.json").read_bytes()
    os.chmod(folder, 0o500)
    try:
        sent += 1
        deliver(me, chat, sent)
        time.sleep(8)
        assert (folder / "checkpoint.json").read_bytes() == before
    finally:
        os.chmod(folder, 0o700)
    with suppress(KeyError):
        if me.stack.running["seal"].poll() is not None:
            me.stack.running.pop("seal")
            me.stack.start("seal")
    wait_for(lambda: (folder / "checkpoint.json").read_bytes() != before, "it moves again", 60)
    settle(me, sent)
    say("PASS  checkpoint disk unwritable: old checkpoint kept, moved on once writable")
    return sent


def network_drop_during_send(me: Investigator) -> None:
    """The platform takes the message and the connection dies. It must not be sent again."""
    running = me.stack
    case = me.case("live")
    chat = me.chat(case, "5550001", "telegram")
    running.telegram.drop = True
    assert me.inbound(chat, "a job offer, pay the fee to my bank") == 200
    me.approve_draft(case)
    unknown = "SELECT count(*) FROM chat.dispatches WHERE status = 'UNKNOWN'"
    wait_for(lambda: running.count(unknown) == 1, "the send is marked UNKNOWN", 60)
    running.telegram.drop = False
    time.sleep(20)  # Longer than the reconciler's turn.
    assert len(running.telegram.sends) == 1, "it was sent again"
    say("PASS  network dropped during a send: UNKNOWN, held for a person, never sent twice")


def fill(admin: psycopg.Connection) -> None:
    """Write until PostgreSQL says that there is no space left."""
    for _ in range(1_000):
        try:
            admin.execute(
                "INSERT INTO public.filler SELECT decode(repeat(md5(random()::text), 8192), 'hex')"
                " FROM generate_series(1, 20)"
            )
        except psycopg.errors.DiskFull:
            say("      the database disk is full")
            return
    raise AssertionError("the disk never filled")


def disk_full() -> None:
    """The database disk fills up. Its data folder is held in memory with a size limit."""
    with stack(disk="300m") as running, investigator(running) as me:
        chat = me.chat(me.case(), "1001")
        deliver(me, chat, 1)
        settle(me, 1)
        with running.server.connect_as_superuser("case_db") as admin:
            admin.execute("CREATE TABLE public.filler (data bytea)")
            # Kept as written. Compressed, the filler would hardly take any space.
            admin.execute("ALTER TABLE public.filler ALTER data SET STORAGE EXTERNAL")
            fill(admin)
        with suppress(httpx.HTTPError):
            status = me.inbound(chat, "while the disk is full", 2)
            say(f"      disk full: the platform is answered {status}")
        wait_until_ready(running.server)
        with running.server.connect_as_superuser("case_db") as admin:
            admin.execute("DROP TABLE public.filler")
        for name in [
            name for name, process in running.running.items() if process.poll() is not None
        ]:
            running.running.pop(name)
            running.start(name)
        deliver(me, chat, 2)
        settle(me, 2)
    say("PASS  database disk full, then freed: nothing lost or doubled")


def main() -> None:
    with stack() as running, investigator(running) as me:
        chat = me.chat(me.case(), "1001")
        deliver(me, chat, 1)
        settle(me, 1)
        sent = kill_each_process(me, chat, 1)
        sent = stop_postgres(me, chat, sent)
        sent = model_offline(me, chat, sent)
        checkpoint_unwritable(me, chat, sent)
        network_drop_during_send(me)
    disk_full()
    say("\nAll drills passed.")


if __name__ == "__main__":
    main()
