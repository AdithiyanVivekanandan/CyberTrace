"""An investigator sends by hand, settles an unclear send, and the agent takes over again."""

from uuid import UUID

import pytest
from pydantic import JsonValue

from cybertrace.connectors.base import SendResult
from tests.conftest import PostgresServer
from tests.integration.api.conftest import Api
from tests.integration.api.world import People, add_people, add_world, send
from tests.integration.dispatch.harness import FakePlatform, dispatch, forget_sends
from tests.integration.evidence import add_event, relay_all
from tests.integration.scene import Scene


@pytest.fixture
def people(api_url: str, migrated_server: PostgresServer) -> People:
    forget_sends(migrated_server)
    api = Api(api_url, migrated_server)
    try:
        return add_people(api)
    finally:
        api.client.close()


class Engagement:
    """The world's engagement, approved and ready to talk in."""

    def __init__(self, api: Api, people: People, server: PostgresServer) -> None:
        self.api, self.world, self.server = api, add_world(api, people), server
        self.token = people.tokens["lead"]
        self.case = f"/v1/cases/{self.world.case_id}"
        with api.admin() as admin:
            admin.execute(
                "UPDATE control.engagements SET reply_allowed = true WHERE engagement_id = %s",
                (self.world.engagement_id,),
            )
            admin.execute(
                "UPDATE chat.dispatches SET status = 'CANCELED' WHERE dispatch_id = %s",
                (self.world.dispatch_id,),
            )

    def command(self, name: str, epoch: int) -> None:
        path = f"{self.case}/engagements/{self.world.engagement_id}/commands"
        body: dict[str, JsonValue] = {"command": name, "expected_epoch": epoch}
        response = send(self.api, self.token, "POST", path, body)
        assert response.status_code == 200, response.text

    def reply(
        self, text: str, epoch: int, key: str | None = None
    ) -> tuple[int, dict[str, JsonValue]]:
        path = f"{self.case}/threads/{self.world.thread_id}/manual-replies"
        body: dict[str, JsonValue] = {"text": text, "expected_epoch": epoch}
        response = send(self.api, self.token, "POST", path, body, key)
        return response.status_code, response.json()

    def statuses(self) -> list[str]:
        response = send(self.api, self.token, "GET", f"{self.case}/dispatches")
        return sorted(item["status"] for item in response.json()["items"])

    def participant_says(self, text: str) -> None:
        route = self.one("SELECT route_id FROM chat.threads WHERE thread_id = %s")
        assert isinstance(route, UUID)
        with self.api.admin() as admin:
            tenant = admin.execute(
                "SELECT tenant_id FROM control.cases WHERE case_id = %s", (self.world.case_id,)
            ).fetchone()
        assert tenant
        scene = Scene(
            self.server,
            tenant[0],
            UUID(int=0),
            self.world.case_id,
            self.world.participant_id,
            self.world.connection_id,
            self.world.engagement_id,
            route,
            "thread-w",
        )
        add_event(scene, text)
        relay_all(self.server)

    def asked_again(self, because: str) -> object:
        """How many reply jobs were queued for this reason."""
        return self.one(
            "SELECT count(*) FROM work.jobs j JOIN chat.threads t USING (case_id)"
            " WHERE t.thread_id = %s AND j.work_key LIKE '%%:' || %s",
            because,
        )

    def one(self, query: str, *more: str) -> object:
        with self.api.admin() as admin:
            row = admin.execute(query.encode(), (self.world.thread_id, *more)).fetchone()
            return row[0] if row else None


async def lost() -> SendResult:
    return SendResult("unknown", b"", error_code="TIMEOUT")


def test_a_manual_reply_is_queued_once_and_sent_by_the_dispatcher(
    api: Api, people: People, migrated_server: PostgresServer
) -> None:
    talk = Engagement(api, people, migrated_server)
    talk.command("approve", 1)
    talk.command("takeover", 2)
    first = talk.reply("I will call you.", 3, "key-1")
    assert first == talk.reply("I will call you.", 3, "key-1")
    assert first[0] == 202
    assert first[1]["status"] == "QUEUED"
    platform = FakePlatform()
    dispatch(migrated_server, platform)
    assert platform.sent == ["I will call you."]
    assert talk.statuses() == ["ACCEPTED", "CANCELED"]


@pytest.mark.parametrize(
    ("text", "epoch", "status", "code"),
    [
        ("hello", 1, 409, "EPOCH_CONFLICT"),
        ("Please send me the OTP you received", 2, 422, "VALIDATION_FAILED"),
    ],
)
def test_a_manual_reply_is_refused(
    api: Api,
    people: People,
    migrated_server: PostgresServer,
    text: str,
    epoch: int,
    status: int,
    code: str,
) -> None:
    talk = Engagement(api, people, migrated_server)
    talk.command("approve", 1)
    got, body = talk.reply(text, epoch)
    assert got == status, body
    error = body["error"]
    assert isinstance(error, dict)
    assert error["code"] == code


def test_reconciling_an_unknown_send_lifts_the_hold(
    api: Api, people: People, migrated_server: PostgresServer
) -> None:
    talk = Engagement(api, people, migrated_server)
    talk.command("approve", 1)
    dispatch_id = talk.reply("Which company?", 2)[1]["dispatch_id"]
    dispatch(migrated_server, FakePlatform(lost))
    held = "SELECT automation_hold FROM chat.threads WHERE thread_id = %s"
    assert talk.one(held) is True
    talk.participant_says("hello?")  # While held, nobody answers this.
    path = f"{talk.case}/dispatches/{dispatch_id}/reconcile"
    found: dict[str, JsonValue] = {"outcome": "accepted", "note": "It is on the phone."}
    response = send(api, talk.token, "POST", path, found)
    assert response.status_code == 200, response.text
    assert response.json()["status"] == "ACCEPTED"
    assert talk.one(held) is False
    assert talk.asked_again(f"reconciled:{dispatch_id}") == 1
    assert send(api, talk.token, "POST", path, found).status_code == 422


def test_resume_asks_the_agent_about_the_newest_message_again(
    api: Api, people: People, migrated_server: PostgresServer
) -> None:
    talk = Engagement(api, people, migrated_server)
    talk.command("approve", 1)
    talk.command("pause", 2)
    talk.participant_says("are you there?")
    talk.command("resume", 3)
    assert talk.asked_again("resume:4") == 1
