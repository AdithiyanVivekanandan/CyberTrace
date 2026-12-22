from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from uuid import UUID, uuid4

import httpx
import pytest
from cybertrace_contracts.api import ErrorResponse
from cybertrace_contracts.names import ErrorCode

from cybertrace.api.errors import STATUS
from cybertrace.api.middleware import MAX_BODY_BYTES
from tests.integration.api.conftest import ORIGIN, Api

LEAKS = ["planted-secret", "control.", "SELECT", "Traceback", "psycopg", "sqlalchemy", ".py"]


def check_error(response: httpx.Response, status: int, code: str) -> None:
    assert response.status_code == status, response.text
    assert ErrorResponse.model_validate_json(response.content).error.code == code
    assert not [leak for leak in LEAKS if leak in response.text]
    assert UUID(response.headers["x-request-id"])


def create(api: Api, token: str, ref: str, key: str | None, **options: object) -> httpx.Response:
    headers = api.cookie(token) | ({"Idempotency-Key": key} if key else {})
    return api.client.post(f"/test/cases/{ref}", headers=headers, params=options)  # type: ignore[arg-type]


def count_cases(api: Api, ref: str) -> int:
    with api.admin() as admin:
        row = admin.execute("SELECT count(*) FROM control.cases WHERE case_ref = %s", (ref,))
        return int(row.fetchall()[0][0])


@pytest.fixture
def token(api: Api) -> str:
    return api.log_in(api.add_user())


@pytest.mark.parametrize(
    ("state", "get_answer", "post_answer"),
    [
        ("CT403", (403, "FORBIDDEN"), (403, "FORBIDDEN")),
        ("CT409", (409, "CONFLICT"), (409, "CONFLICT")),
        ("CT410", (409, "IDEMPOTENCY_MISMATCH"), (409, "IDEMPOTENCY_MISMATCH")),
        ("CT422", (422, "INVALID_TRANSITION"), (422, "INVALID_TRANSITION")),
        ("42501", (404, "NOT_FOUND"), (403, "FORBIDDEN")),
        ("23505", (409, "CONFLICT"), (409, "CONFLICT")),
        ("23503", (422, "VALIDATION_FAILED"), (422, "VALIDATION_FAILED")),
        ("23514", (422, "VALIDATION_FAILED"), (422, "VALIDATION_FAILED")),
        ("22P02", (422, "VALIDATION_FAILED"), (422, "VALIDATION_FAILED")),
        ("57014", (503, "UNAVAILABLE"), (503, "UNAVAILABLE")),
        ("40P01", (503, "UNAVAILABLE"), (503, "UNAVAILABLE")),
        ("42P01", (500, "INTERNAL_ERROR"), (500, "INTERNAL_ERROR")),
        ("P0001", (500, "INTERNAL_ERROR"), (500, "INTERNAL_ERROR")),
    ],
)
def test_each_sqlstate_has_one_safe_answer(
    api: Api, token: str, state: str, get_answer: tuple[int, str], post_answer: tuple[int, str]
) -> None:
    path = f"/test/raise/{state}"
    check_error(api.client.get(path, headers=api.cookie(token)), *get_answer)
    check_error(api.client.post(path, headers=api.cookie(token)), *post_answer)


def test_every_error_code_has_a_status() -> None:
    assert set(STATUS) == set(ErrorCode.__args__)  # type: ignore[attr-defined]


def test_a_failed_commit_is_never_reported_as_success(api: Api, token: str) -> None:
    ref = str(uuid4())
    response = api.client.post(f"/test/lost-before-commit/{ref}", headers=api.cookie(token))
    check_error(response, 503, "UNAVAILABLE")
    assert count_cases(api, ref) == 0


def test_other_errors_have_the_same_shape(api: Api, token: str) -> None:
    check_error(api.client.get("/nothing-here"), 404, "NOT_FOUND")
    check_error(api.client.post("/v1/me"), 405, "METHOD_NOT_ALLOWED")
    check_error(api.client.get("/test/hidden-table", headers=api.cookie(token)), 404, "NOT_FOUND")


def chunks() -> Iterator[bytes]:
    for _ in range(MAX_BODY_BYTES // 100_000 + 1):
        yield b" " * 100_000


@pytest.mark.parametrize("chunked", [True, False])
def test_large_body_is_refused(api: Api, chunked: bool) -> None:
    content = chunks() if chunked else b"".join(chunks())
    headers = {"Content-Type": "application/json"}
    response = api.client.post("/v1/auth/login", content=content, headers=headers)
    check_error(response, 413, "BODY_TOO_LARGE")


def test_security_headers_are_on_every_answer(api: Api) -> None:
    for response in (api.client.get("/health"), api.me(None), api.client.get("/nothing-here")):
        assert response.headers["x-content-type-options"] == "nosniff"
        assert response.headers["x-frame-options"] == "DENY"
        assert response.headers["cache-control"] == "no-store"


def test_cors_allows_only_the_listed_origin(api: Api) -> None:
    def preflight(origin: str, method: str = "POST") -> httpx.Response:
        headers = {"Origin": origin, "Access-Control-Request-Method": method}
        return api.client.options("/v1/auth/login", headers=headers)

    allowed = preflight(ORIGIN)
    assert allowed.status_code == 200
    assert allowed.headers["access-control-allow-origin"] == ORIGIN
    assert allowed.headers["access-control-allow-credentials"] == "true"
    assert UUID(allowed.headers["x-request-id"])
    for refused in (preflight("https://evil.example"), preflight(ORIGIN, "DELETE")):
        check_error(refused, 403, "ORIGIN_REFUSED")
        assert refused.headers["x-content-type-options"] == "nosniff"
        assert "access-control-allow-origin" not in refused.headers
    # An error can be read by the dashboard too.
    assert api.me(None).headers["access-control-allow-origin"] == ORIGIN


def test_health_and_readiness(api: Api) -> None:
    assert api.client.get("/health").json() == {"status": "ok"}
    assert api.client.get("/ready").json() == {"status": "ok"}


def test_same_key_and_body_runs_once_and_returns_the_stored_reply(api: Api, token: str) -> None:
    ref = str(uuid4())
    first = create(api, token, ref, "key-1")
    second = create(api, token, ref, "key-1")
    assert first.status_code == second.status_code == 201
    assert first.json() == second.json()
    assert count_cases(api, ref) == 1


def test_same_key_with_another_request_is_refused(api: Api, token: str) -> None:
    ref, other = str(uuid4()), str(uuid4())
    assert create(api, token, ref, "key-1").status_code == 201
    check_error(create(api, token, other, "key-1"), 409, "IDEMPOTENCY_MISMATCH")
    check_error(create(api, token, ref, "key-1", fail=True), 409, "IDEMPOTENCY_MISMATCH")
    assert count_cases(api, other) == 0


def test_two_users_can_use_the_same_key(api: Api, token: str) -> None:
    ref, other_token = str(uuid4()), api.log_in(api.add_user())
    replies = [create(api, user, ref, "shared") for user in (token, other_token)]
    assert [reply.status_code for reply in replies] == [201, 201]
    assert replies[0].json() != replies[1].json()


@pytest.mark.parametrize("key", [None, "x" * 201])
def test_missing_or_long_key_is_refused(api: Api, token: str, key: str | None) -> None:
    check_error(create(api, token, "x", key), 400, "IDEMPOTENCY_KEY_REQUIRED")


def test_command_that_crashed_halfway_leaves_nothing_and_can_be_repeated(
    api: Api, token: str
) -> None:
    ref = str(uuid4())
    crashed = create(api, token, ref, "key-1", fail=True)
    check_error(crashed, 500, "INTERNAL_ERROR")
    # The dashboard can read even this error.
    assert crashed.headers["access-control-allow-origin"] == ORIGIN
    assert count_cases(api, ref) == 0
    assert create(api, token, ref, "key-1").status_code == 201


def test_identical_requests_at_the_same_moment_run_once(api: Api, token: str) -> None:
    ref, workers = str(uuid4()), 6
    barrier = Barrier(workers)

    def send(_: int) -> httpx.Response:
        barrier.wait(timeout=20)
        return create(api, token, ref, "key-1")

    with ThreadPoolExecutor(workers) as threads:
        replies = list(threads.map(send, range(workers)))
    assert {reply.status_code for reply in replies} == {201}
    assert len({reply.text for reply in replies}) == 1
    assert count_cases(api, ref) == 1


def test_an_open_stream_holds_no_database_connection(api: Api, token: str) -> None:
    response = api.client.get("/test/stream", headers=api.cookie(token))
    assert response.text == "0\n"
