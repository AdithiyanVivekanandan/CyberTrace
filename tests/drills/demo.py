"""The six organizer demonstrations (section E), end to end, with simulated platforms.

Run: make demo. Add ARGS="--model http://127.0.0.1:11434/v1" to write the replies with a real model
and ARGS="--keep <folder>" to keep the report files.
"""

import argparse
import hashlib
from functools import partial
from pathlib import Path

from tests.drills.stack import Investigator, Stack, investigator, say, stack, wait_for

OFFER = "Hello, we have a part time job for you. The fee goes to UPI ravi.kumar@okaxis. Interested?"
DETAILS = "Call me on 98765 43210 or mail hr@quickjobs.example, see https://quickjobs.example/join"
NEWS = "The money now goes to a bank account, not the company. Do you agree?"


SENT = "SELECT count(*) FROM chat.dispatches WHERE status = 'ACCEPTED'"


def sent_at_least(running: Stack, number: int) -> bool:
    return running.count(SENT) >= number


def step(number: int, name: str) -> None:
    say(f"\n== Demonstration {number}: {name}")


def passed(line: str) -> None:
    say(f"   PASS  {line}")


def website(me: Investigator, number: int, origin: str) -> None:
    """An enquiry typed by the investigator goes through the browser; the shop's answer returns."""
    case = me.case("live")
    me.chat(case, f"{origin}/contact", "website", origin, ("web_enquiry", "web_chat"))
    [thread] = me.items(f"{case}/threads")
    path = f"{case}/threads/{thread['thread_id']}"
    enquiry = {"text": "Is the table still available?", "expected_epoch": 2}
    me.call("POST", f"{path}/manual-replies", enquiry, 202)

    def answered() -> bool:
        turns = me.items(f"{path}/turns")
        return any(turn["direction"] == "inbound" for turn in turns)

    wait_for(answered, "the website answers", 120)
    passed(f"website {number}: enquiry sent through the browser, answer recorded")


def run(me: Investigator, keep: Path | None) -> None:
    running = me.stack
    case = me.case()

    step(1, "two messaging connections and two e-commerce websites (all simulated)")
    first = me.chat(case, "1001")
    second = me.chat(case, "2002")
    for number, chat in enumerate((first, second), start=1):
        assert me.inbound(chat, OFFER) == 200
        reply = me.approve_draft(case)
        wait_for(partial(sent_at_least, running, number), "the reply is sent")
        passed(f"connection {number}: received, AI reply sent after approval: {reply!r}")
    for number, origin in enumerate(running.shops, start=1):
        website(me, number, origin)

    step(2, "a new, unexpected piece of information gets a fitting follow-up")
    assert me.inbound(first, NEWS) == 200
    follow_up = me.approve_draft(case)
    passed(f"after news about a bank account the agent asked: {follow_up!r}")

    step(3, "several indicators, each linked to its original message")
    assert me.inbound(first, DETAILS) == 200
    wanted = {"phone", "email", "upi_id", "url"}

    def found() -> list[dict[str, object]]:
        return me.items(f"{case}/observations?limit=100")

    wait_for(lambda: wanted <= {o["obs_type"] for o in found()}, "the indicators are extracted")
    for observation in found():
        source = me.call("GET", f"{case}/observations/{observation['observation_id']}/source")
        assert source, observation
    passed(f"{len(found())} findings, each with its source span: {sorted(wanted)} among them")

    step(4, "the same identifier across two conversations")
    wait_for(lambda: me.items(f"{case}/links"), "a link is suggested")
    link = me.items(f"{case}/links")[0]
    passed(f"{link['relation_type']} ({link['strength']}), status {link['status']}: a lead only")

    step(5, "pause, review findings, decide the suggested association")
    path = f"{case}/engagements/{first.engagement_id}/commands"
    me.call("POST", path, {"command": "pause", "expected_epoch": 2}, 200)
    sent = running.count("SELECT count(*) FROM chat.dispatches")
    assert me.inbound(first, "Are you there? Reply now") == 200
    wait_for(
        lambda: (
            running.count(
                "SELECT count(*) FROM work.jobs WHERE status IN ('QUEUED','RUNNING','RETRY_WAIT')"
            )
            == 0
        ),
        "the new message is processed",
    )
    assert running.count("SELECT count(*) FROM chat.dispatches") == sent
    passed("paused: the new message was recorded and nothing was sent")
    observation = found()[0]
    me.call(
        "POST",
        f"{case}/observations/{observation['observation_id']}/reviews",
        {"decision": "accept", "expected_state": "PENDING"},
    )
    link = me.items(f"{case}/links")[0]
    me.call(
        "POST",
        f"{case}/links/{link['link_id']}/reviews",
        {
            "decision": "reject",
            "revision": link["revision"],
            "expected_status": "PENDING",
            "rationale": "A shared payment ID alone is not enough",
        },
    )
    passed("one finding accepted, the suggested association rejected")

    step(6, "export of the conversation, the indicators and an evidence-linked report")
    snapshot = me.call("POST", f"{case}/snapshots", {}, 202)["job_id"]
    wait_for(
        lambda: any(s["snapshot_id"] == snapshot for s in me.items(f"{case}/snapshots")),
        "the snapshot is ready",
    )
    wanted_report = me.call("POST", f"{case}/snapshots/{snapshot}/reports", {}, 202)["job_id"]
    wait_for(
        lambda: any(r["report_id"] == wanted_report for r in me.items(f"{case}/reports")),
        "the report is written",
    )
    report = next(r for r in me.items(f"{case}/reports") if r["report_id"] == wanted_report)
    for export in report["exports"]:
        response = me.api.client.get(
            f"{case}/exports/{export['export_id']}", headers=me.api.cookie(me.token)
        )
        assert hashlib.sha256(response.content).hexdigest() == export["sha256"]
        if keep:
            suffix = "zip" if export["format"] == "evidence_zip" else export["format"]
            (keep / f"example-report.{suffix}").write_bytes(response.content)
    passed(f"{report['kind']} report: {len(report['exports'])} files, every digest matches")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", help="address of a real model server")
    parser.add_argument("--keep", type=Path, help="folder for the report files")
    options = parser.parse_args()
    if options.keep:
        options.keep.mkdir(parents=True, exist_ok=True)
    say(f"Model: {options.model or 'SIMULATED (scripted replies)'}")
    with stack(options.model) as running, investigator(running) as me:
        try:
            run(me, options.keep)
            running.check_alive()
        except AssertionError:
            for name in running.running:
                say(f"--- {name}\n{running.log(name)[-800:]}")
            raise
    say("\nAll six demonstrations passed, with simulated platforms.")


if __name__ == "__main__":
    main()
