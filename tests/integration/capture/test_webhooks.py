import hashlib
import json
import socket
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from urllib.parse import urlsplit
from uuid import uuid4

import httpx
import pytest
from pydantic import JsonValue
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

from cybertrace.capture import repo
from cybertrace.capture.app import MAX_BODY_BYTES
from cybertrace.db.logins import LOGINS
from tests.conftest import PostgresServer, connect_login
from tests.integration.capture.conftest import (
    WEBHOOK_SECRET,
    count,
    counts,
    element,
    post_batch,
    post_update,
    stored,
    update,
)
from tests.integration.scene import Scene, add_scene
from tests.processes import wait_until


def rejections(scene: Scene) -> list[tuple[str, int, bytes, bool, str | None]]:
    with scene.evidence_db() as admin:
        return admin.execute(
            "SELECT reason, byte_length, sha256, receipt_id IS NOT NULL, element_path"
            " FROM capture.rejections WHERE connection_id = %s ORDER BY element_path",
            (scene.connection_id,),
        ).fetchall()


def test_a_telegram_message_is_stored_unchanged(capture_url: str, telegram_scene: Scene) -> None:
    body = json.dumps(update(1, "Pay 98765 43210 கடை 😀"), indent=3).encode()
    assert post_update(capture_url, telegram_scene.connection_id, body).status_code == 200
    with telegram_scene.evidence_db() as admin:
        [receipt] = admin.execute(
            "SELECT raw_bytes, sha256, evidence_form, environment, auth_method, tenant_id"
            " FROM capture.receipts WHERE connection_id = %s",
            (telegram_scene.connection_id,),
        ).fetchall()
        [event] = admin.execute(
            "SELECT kind, provider_event_id, revision, provider_thread_ref, provider_message_ref,"
            " direction, origin, route_id, case_id, engagement_id, canonical_text,"
            " extract(epoch FROM provider_time)::bigint"
            " FROM capture.events WHERE connection_id = %s",
            (telegram_scene.connection_id,),
        ).fetchall()
    assert receipt == (
        body,
        hashlib.sha256(body).digest(),
        "original",
        "authorized_test",
        "telegram_secret_token",
        telegram_scene.tenant_id,
    )
    assert event == (
        "message_received",
        "1",
        1,
        "1001",
        "5",
        "inbound",
        "participant",
        telegram_scene.route_id,
        telegram_scene.case_id,
        telegram_scene.engagement_id,
        "Pay 98765 43210 கடை 😀",
        1_766_000_000,
    )
    assert counts(telegram_scene) == stored(receipts=1, events=1)


def test_messages_without_text(capture_url: str, telegram_scene: Scene) -> None:
    photo = update(1)
    message = photo["message"]
    assert isinstance(message, dict)
    del message["text"]
    captioned = update(2, message_id=6, caption="கடை")
    second = captioned["message"]
    assert isinstance(second, dict)
    del second["text"]
    for body in (photo, captioned):
        assert post_update(capture_url, telegram_scene.connection_id, body).status_code == 200
    with telegram_scene.evidence_db() as admin:
        texts = admin.execute(
            "SELECT canonical_text FROM capture.events WHERE connection_id = %s"
            " ORDER BY capture_seq",
            (telegram_scene.connection_id,),
        ).fetchall()
    assert texts == [(None,), ("கடை",)]


def deliveries(scene: Scene) -> list[tuple[str, int, bool]]:
    with scene.evidence_db() as admin:
        return admin.execute(
            "SELECT e.kind, e.revision, d.same_bytes FROM capture.receipt_events d"
            " JOIN capture.events e ON e.event_id = d.event_id"
            " JOIN capture.receipts r ON r.receipt_id = d.receipt_id"
            " WHERE d.connection_id = %s ORDER BY r.received_at",
            (scene.connection_id,),
        ).fetchall()


def test_it5_redelivery_conflict_and_edit_are_three_cases(
    capture_url: str, telegram_scene: Scene
) -> None:
    first = update(1, "original")
    reordered = json.dumps(dict(reversed(first.items())), indent=1).encode()
    bodies: list[bytes | JsonValue] = [first, first, reordered, update(1, "conflicting")]
    bodies += [update(2, "edited", edited=1_766_000_100)] * 2
    for body in bodies:
        assert post_update(capture_url, telegram_scene.connection_id, body).status_code == 200
    assert deliveries(telegram_scene) == [
        ("message_received", 1, True),
        ("message_received", 1, True),
        ("message_received", 1, True),  # The same content, written differently.
        ("message_received", 1, False),
        ("message_edited", 2, True),
        ("message_edited", 2, True),
    ]
    assert counts(telegram_scene) == stored(receipts=6, events=2)
    with telegram_scene.evidence_db() as admin:
        texts = admin.execute(
            "SELECT canonical_text FROM capture.events WHERE connection_id = %s"
            " ORDER BY capture_seq",
            (telegram_scene.connection_id,),
        ).fetchall()
    assert texts == [("original",), ("edited",)]


def test_it5_updates_out_of_order(capture_url: str, telegram_scene: Scene) -> None:
    for body in (
        update(12, "second edit", edited=1_766_000_200),
        update(10, "original"),
        update(11, "first edit", edited=1_766_000_100),
        update(13, "other message", message_id=6, edited=1_766_000_100),
    ):
        assert post_update(capture_url, telegram_scene.connection_id, body).status_code == 200
    kinds = [(kind, revision) for kind, revision, _ in deliveries(telegram_scene)]
    assert kinds == [
        ("message_edited", 2),
        ("message_received", 1),
        ("message_edited", 3),
        ("message_edited", 2),
    ]


def test_it5_duplicates_at_the_same_moment(capture_url: str, telegram_scene: Scene) -> None:
    barrier = Barrier(5)

    def deliver(_: int) -> int:
        barrier.wait(timeout=20)
        return post_update(capture_url, telegram_scene.connection_id, update(1)).status_code

    with ThreadPoolExecutor(5) as pool:
        assert list(pool.map(deliver, range(5))) == [200] * 5
    assert counts(telegram_scene) == stored(receipts=5, events=1)


def test_it5_two_deliveries_that_overlap(capture_url: str, telegram_scene: Scene) -> None:
    """Both are inside their transaction, before the insert, at the same time."""
    connection_id = telegram_scene.connection_id
    waiting = "SELECT count(DISTINCT pid) FROM pg_locks WHERE NOT granted"
    with (
        telegram_scene.evidence_db() as admin,
        telegram_scene.evidence_db() as observer,
        ThreadPoolExecutor(2) as pool,
    ):
        with admin.transaction():
            admin.execute("LOCK TABLE capture.events IN SHARE MODE")  # Reads work, inserts wait.
            answers = [
                pool.submit(post_update, capture_url, connection_id, body)
                for body in (update(1), update(1))
            ]
            wait_until(lambda: observer.execute(waiting).fetchone() == (2,))
        assert [answer.result(timeout=20).status_code for answer in answers] == [200, 200]
    assert counts(telegram_scene) == stored(receipts=2, events=1)


def test_it6_a_mixed_batch_keeps_only_what_is_in_scope(
    capture_url: str, simulated_scene: Scene
) -> None:
    outside = element("e2", "only-in-it6-out-of-scope", thread="only-in-it6-stranger")
    broken = element("e4", "only-in-it6-broken", extra="x")
    items = [element("e1", "in scope"), outside, element("e3", "also in scope"), broken]
    answer = post_batch(capture_url, simulated_scene.connection_id, *items)
    assert answer.status_code == 200
    wrapper = answer.request.content
    with simulated_scene.evidence_db() as admin:
        [(form, raw, wrapper_digest)] = admin.execute(
            "SELECT evidence_form, raw_bytes, wrapper_sha256 FROM capture.receipts"
            " WHERE connection_id = %s",
            (simulated_scene.connection_id,),
        ).fetchall()
        for table in ("receipts", "events", "rejections", "receipt_events"):
            rows = admin.execute(f"SELECT t::text FROM capture.{table} t").fetchall()  # noqa: S608
            assert not [
                row for row in rows if "only-in-it6-" in row[0] or "only-in-it6-stranger" in row[0]
            ]
    assert (form, wrapper_digest) == ("filtered_projection", hashlib.sha256(wrapper).digest())
    assert b"only-in-it6-" not in raw
    assert json.loads(raw) == {
        "elements": [
            {"path": "elements[0]", "element": items[0]},
            {"path": "elements[2]", "element": items[2]},
        ]
    }
    found = [(reason, linked, path) for reason, _, _, linked, path in rejections(simulated_scene)]
    assert found == [
        ("unrouted_thread", True, "elements[1]"),
        ("malformed", True, "elements[3]"),
    ]
    assert count(simulated_scene, "events") == count(simulated_scene, "outbox") == 2


def test_a_batch_in_scope_keeps_its_original_bytes(
    capture_url: str, simulated_scene: Scene
) -> None:
    items = [element("e1", "a"), element("e1", "a"), element("e2", None, kind="message_deleted")]
    answer = post_batch(capture_url, simulated_scene.connection_id, *items)
    with simulated_scene.evidence_db() as admin:
        [(raw, origin)] = admin.execute(
            "SELECT DISTINCT r.raw_bytes, e.origin FROM capture.receipts r"
            " JOIN capture.events e ON e.first_receipt_id = r.receipt_id"
            " WHERE r.connection_id = %s",
            (simulated_scene.connection_id,),
        ).fetchall()
    assert (raw, origin) == (answer.request.content, "simulation")
    assert (count(simulated_scene, "events"), count(simulated_scene, "deliveries")) == (2, 3)


@pytest.mark.parametrize("secret", ["wrong", "", None, WEBHOOK_SECRET + "x", "ü"])
def test_a_bad_signature(capture_url: str, telegram_scene: Scene, secret: str | None) -> None:
    headers = {} if secret is None else {"X-Telegram-Bot-Api-Secret-Token": secret.encode()}
    url = f"{capture_url}/hooks/{telegram_scene.connection_id}"
    body = json.dumps(update(1)).encode()
    assert httpx.post(url, content=body, headers=headers).status_code == 401  # type: ignore[arg-type]
    digest = hashlib.sha256(body).digest()
    assert rejections(telegram_scene) == [("bad_signature", len(body), digest, False, None)]
    assert counts(telegram_scene) == stored(receipts=0, events=0, rejections=1)


def test_a_connection_without_a_stored_secret_accepts_nothing(
    capture_url: str, telegram_scene: Scene
) -> None:
    with telegram_scene.case_db() as admin:
        admin.execute(
            "UPDATE channel.connections SET secret_ref = NULL WHERE connection_id = %s",
            (telegram_scene.connection_id,),
        )
    assert post_update(capture_url, telegram_scene.connection_id, update(1)).status_code == 401


def test_unknown_connections(
    capture_url: str, migrated_server: PostgresServer, telegram_scene: Scene
) -> None:
    polled = add_scene(migrated_server, "telegram", "polling")
    # A website has no webhook connector. Every messaging platform has one since step 14.
    unsupported = add_scene(migrated_server, "website", "webhook")
    marker = f"marker-{uuid4()}".encode()
    for reference in (uuid4(), "not-an-id", polled.connection_id, unsupported.connection_id):
        answer = httpx.post(f"{capture_url}/hooks/{reference}", content=marker)
        assert answer.status_code == 404
    with telegram_scene.evidence_db() as admin:
        rows = admin.execute(
            "SELECT reason, provider FROM capture.rejections WHERE sha256 = %s ORDER BY provider",
            (hashlib.sha256(marker).digest(),),
        ).fetchall()
    assert [row[0] for row in rows] == ["unknown_connection"] * 4


END_ROUTE = {
    "revoked": "UPDATE control.thread_routes SET status = 'revoked', valid_to = now()"
    " WHERE route_id = %(route_id)s",
    "terminated": "UPDATE control.engagements SET mode = 'TERMINATED'"
    " WHERE engagement_id = %(engagement_id)s",
    "expired": "UPDATE control.engagements SET expires_at = now()"
    " WHERE engagement_id = %(engagement_id)s",
    "consent withdrawn": "UPDATE control.test_participants SET revoked_at = now()"
    " WHERE participant_id = %(participant_id)s",
    "disconnected": "UPDATE channel.connections SET auth_state = 'DISCONNECTED'"
    " WHERE connection_id = %(connection_id)s",
}


@pytest.mark.parametrize("ending", END_ROUTE)
def test_a_thread_whose_route_ended(capture_url: str, telegram_scene: Scene, ending: str) -> None:
    ids = {name: value for name, value in vars(telegram_scene).items() if name.endswith("_id")}
    with telegram_scene.case_db() as admin:
        admin.execute(END_ROUTE[ending].encode(), ids)
    assert post_update(capture_url, telegram_scene.connection_id, update(1)).status_code == 200
    assert [row[0] for row in rejections(telegram_scene)] == ["route_revoked"]
    assert counts(telegram_scene) == stored(receipts=0, events=0, rejections=1)


def in_group() -> JsonValue:
    group = update(1)
    message = group["message"]
    assert isinstance(message, dict)
    message["chat"] = {"id": 1001, "type": "group"}
    return group


UNROUTED: list[JsonValue] = [
    update(1, "planted-text", chat=2002),
    in_group(),
    {"update_id": 1, "my_chat_member": {"chat": {"id": 1001, "type": "private"}}},
    {"update_id": 1},
]


@pytest.mark.parametrize(
    "body",
    UNROUTED,
    ids=["stranger", "group", "other update type", "empty update"],
)
def test_what_belongs_to_no_conversation(
    capture_url: str, telegram_scene: Scene, body: JsonValue
) -> None:
    assert post_update(capture_url, telegram_scene.connection_id, body).status_code == 200
    assert [row[0] for row in rejections(telegram_scene)] == ["unrouted_thread"]
    assert count(telegram_scene, "receipts") == 0


@pytest.mark.parametrize(
    "body",
    [
        b"",
        b"\xff\xfe",
        b"[]",
        b"{",
        b'{"message": {}}',
        b"[" * 100_000,
        b'{"update_id": ' + b"9" * 5_000 + b"}",
        json.dumps(update(1, "nul \x00 character")).encode(),
        json.dumps(update(1, "half \ud83d character")).encode(),
        json.dumps(update(1, date=10**15)).encode(),
        json.dumps({"update_id": "1", "message": update(1)["message"]}).encode(),
    ],
)
def test_malformed_deliveries_are_not_sent_forever(
    capture_url: str, telegram_scene: Scene, body: bytes
) -> None:
    assert post_update(capture_url, telegram_scene.connection_id, body).status_code == 200
    assert [row[0] for row in rejections(telegram_scene)] == ["malformed"]
    assert count(telegram_scene, "receipts") == 0


def test_an_endless_body_is_cut_off_at_the_limit(capture_url: str, telegram_scene: Scene) -> None:
    """There is no Content-Length, and the sender never finishes."""
    address = urlsplit(capture_url)
    assert address.hostname
    assert address.port
    with socket.create_connection((address.hostname, address.port), timeout=20) as link:
        head = f"POST /hooks/{telegram_scene.connection_id} HTTP/1.1\r\nHost: x\r\n"
        link.sendall(head.encode() + b"Transfer-Encoding: chunked\r\n\r\n")
        chunk = b"%x\r\n" % 100_000 + b"a" * 100_000 + b"\r\n"
        for _ in range(MAX_BODY_BYTES // 100_000 + 1):
            link.sendall(chunk)
        assert link.recv(20).startswith(b"HTTP/1.1 413")
    [(reason, length, _, _, _)] = rejections(telegram_scene)
    assert reason == "too_large"
    assert MAX_BODY_BYTES < length <= MAX_BODY_BYTES + 100_000


def test_a_false_content_length_is_not_trusted(capture_url: str, telegram_scene: Scene) -> None:
    body = b" " * (MAX_BODY_BYTES + 1)
    answer = post_update(capture_url, telegram_scene.connection_id, body)
    assert answer.status_code == 413
    assert count(telegram_scene, "receipts") == 0


STEPS = [
    "find_connection",
    "find_route",
    "lock_thread",
    "insert_receipt",
    "find_event",
    "insert_event",
    "insert_outbox",
    "insert_delivery",
]


@pytest.fixture
def break_step(monkeypatch: pytest.MonkeyPatch) -> Iterator[Callable[[str, bool], None]]:
    """Make one step of capture fail: before it runs, or by losing the connection after it."""

    def break_it(step: str, lose_connection: bool) -> None:
        original = getattr(repo, step)

        async def broken(connection: AsyncConnection, *arguments: object) -> object:
            if not lose_connection:
                raise RuntimeError("planted-failure")
            result = await original(connection, *arguments)
            kill = text("SELECT pg_terminate_backend(pg_backend_pid())")
            await connection.execute(kill)
            return result

        monkeypatch.setattr(repo, step, broken)

    yield break_it
    monkeypatch.undo()


@pytest.mark.parametrize("lose_connection", [False, True], ids=["fails", "connection lost"])
@pytest.mark.parametrize("step", STEPS)
def test_a_crash_between_receive_and_commit_loses_and_repeats_nothing(
    capture_url: str,
    telegram_scene: Scene,
    break_step: Callable[[str, bool], None],
    monkeypatch: pytest.MonkeyPatch,
    step: str,
    lose_connection: bool,
) -> None:
    break_step(step, lose_connection)
    answer = post_update(capture_url, telegram_scene.connection_id, update(1))
    assert (answer.status_code, answer.content) == (503, b"")
    assert counts(telegram_scene) == stored(receipts=0, events=0)
    monkeypatch.undo()
    assert post_update(capture_url, telegram_scene.connection_id, update(1)).status_code == 200
    assert counts(telegram_scene) == stored(receipts=1, events=1)


def test_capture_cannot_read_text_or_cases(
    capture_url: str, migrated_server: PostgresServer, telegram_scene: Scene
) -> None:
    assert post_update(capture_url, telegram_scene.connection_id, update(1)).status_code == 200
    evidence, case = [login for login in LOGINS if login.process == "capture"]
    hidden = {
        evidence: [
            "SELECT canonical_text FROM capture.events",
            "SELECT raw_bytes FROM capture.receipts",
            "SELECT * FROM capture.custody",
            "SELECT capture.event_for_case(gen_random_uuid(), gen_random_uuid(), 'x', 'x')",
        ],
        case: [],
    }
    with migrated_server.connect_as_superuser(case.database) as admin:
        tables = admin.execute(
            "SELECT schemaname || '.' || tablename FROM pg_tables WHERE schemaname IN"
            " ('control', 'channel', 'work', 'chat', 'intel', 'reports', 'audit')"
        ).fetchall()
    assert len(tables) > 40
    hidden[case] = [f"SELECT 1 FROM {table}" for (table,) in tables]  # noqa: S608
    for login, statements in hidden.items():
        with connect_login(migrated_server, login) as connection:
            for statement in statements:
                with pytest.raises(Exception, match="permission denied"):
                    connection.execute(statement.encode())
