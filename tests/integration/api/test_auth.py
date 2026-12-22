import hashlib
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import httpx
import pytest

from cybertrace.core import passwords
from tests.integration.api.conftest import PASSWORD, Api

WRONG_PASSWORD = "wrong"  # noqa: S105 - a fake password


def code(response: httpx.Response) -> str:
    return str(response.json()["error"]["code"])


def test_login_me_and_logout(api: Api) -> None:
    user = api.add_user()
    token = api.log_in(user)
    me = api.me(token)
    assert me.status_code == 200
    assert me.json() == {
        "user_id": str(user.user_id),
        "tenant_id": me.json()["tenant_id"],
        "email": user.email,
        "display_name": "Test User",
        "role": "investigator",
    }
    out = api.client.post("/v1/auth/logout", headers=api.cookie(token))
    assert out.status_code == 204
    assert 'session=""' in out.headers["set-cookie"]
    refused = api.me(token)
    assert (refused.status_code, code(refused)) == (401, "NOT_AUTHENTICATED")


def test_cookie_is_protected_and_only_its_digest_is_stored(api: Api) -> None:
    user = api.add_user()
    response = api.try_login(user.email.upper())
    api.client.cookies.clear()
    cookie = response.headers["set-cookie"]
    parts = {part.strip().lower() for part in cookie.split(";")[1:]}
    assert {"httponly", "secure", "samesite=strict", "path=/", "max-age=43200"} <= parts
    assert not any(part.startswith("domain") for part in parts)
    token = cookie.split(";")[0].split("=", 1)[1]
    with api.admin() as admin:
        stored = admin.execute(
            "SELECT token_sha256 FROM control.sessions WHERE user_id = %s", (user.user_id,)
        ).fetchall()
        journal = admin.execute(
            "SELECT count(*) FROM audit.journal WHERE action = 'auth.login' AND actor_id = %s",
            (str(user.user_id),),
        ).fetchone()
    assert stored == [(hashlib.sha256(token.encode()).digest(),)]
    assert journal == (1,)


def test_a_new_login_gives_a_new_session_and_ends_the_old_one(api: Api) -> None:
    user = api.add_user()
    old = api.log_in(user)
    response = api.try_login(user.email, cookie=old)
    api.client.cookies.clear()
    new = response.headers["set-cookie"].split(";")[0].split("=", 1)[1]
    assert new != old
    assert api.me(old).status_code == 401
    assert api.me(new).status_code == 200


@pytest.mark.parametrize(
    "change",
    [
        "UPDATE control.sessions SET created_at = now() - interval '2 days',"
        " expires_at = now() - interval '1 second' WHERE user_id = %s",
        "UPDATE control.sessions SET last_seen_at = now() - interval '30 minutes'"
        " WHERE user_id = %s",
        "UPDATE control.sessions SET revoked_at = now() WHERE user_id = %s",
        "UPDATE control.users SET disabled_at = now() WHERE user_id = %s",
    ],
    ids=["expired", "idle", "revoked", "user disabled"],
)
def test_dead_session_is_refused(api: Api, change: str) -> None:
    user = api.add_user()
    token = api.log_in(user)
    assert api.me(token).status_code == 200
    with api.admin() as admin:
        admin.execute(change.encode(), (user.user_id,))
    refused = api.me(token)
    assert (refused.status_code, code(refused)) == (401, "NOT_AUTHENTICATED")


@pytest.mark.parametrize("token", [None, "forged", "x" * 5000, "%00", "é"])
def test_missing_or_forged_session_is_refused(api: Api, token: str | None) -> None:
    headers = {b"Cookie": f"__Host-session={token}".encode()} if token else None
    refused = api.client.get("/v1/me", headers=headers)
    assert (refused.status_code, code(refused)) == (401, "NOT_AUTHENTICATED")


def test_every_failed_login_gives_the_same_answer_after_one_password_check(
    api: Api, monkeypatch: pytest.MonkeyPatch
) -> None:
    known, disabled = api.add_user(), api.add_user()
    with api.admin() as admin:
        admin.execute(
            "UPDATE control.users SET disabled_at = now() WHERE user_id = %s", (disabled.user_id,)
        )
    checked: list[str] = []

    def record(stored_hash: str, password: str) -> bool:
        checked.append(stored_hash.rsplit("$", 2)[0])
        return passwords.HASHER.verify(stored_hash, password) if password == PASSWORD else False

    monkeypatch.setattr(passwords, "verify", record)
    monkeypatch.setattr(passwords, "UNKNOWN_USER_HASH", passwords.hash_password(PASSWORD))
    answers = [
        api.try_login("nobody@example.com"),
        api.try_login(known.email, WRONG_PASSWORD),
        api.try_login(disabled.email),
    ]
    assert {(answer.status_code, answer.text) for answer in answers} == {(401, answers[0].text)}
    assert code(answers[0]) == "LOGIN_FAILED"
    assert not any("set-cookie" in answer.headers for answer in answers)
    # Three checks with the same algorithm and cost.
    assert len(checked) == 3
    assert len(set(checked)) == 1
    assert checked[0].startswith("$argon2id$")


@pytest.mark.parametrize("exists", [True, False])
def test_attempts_are_limited_for_known_and_unknown_emails(api: Api, exists: bool) -> None:
    email = api.add_user().email if exists else "nobody@example.com"
    codes = [code(api.try_login(email, WRONG_PASSWORD)) for _ in range(11)]
    assert codes == ["LOGIN_FAILED"] * 10 + ["TOO_MANY_ATTEMPTS"]
    limited = api.try_login(email.upper())
    assert (limited.status_code, code(limited)) == (429, "TOO_MANY_ATTEMPTS")
    assert api.log_in(api.add_user())


def test_parallel_guesses_cannot_pass_the_limit(api: Api) -> None:
    email, workers = api.add_user().email, 16
    barrier = Barrier(workers)

    def guess(_: int) -> str:
        barrier.wait(timeout=20)
        return code(api.try_login(email, WRONG_PASSWORD))

    with ThreadPoolExecutor(workers) as threads:
        codes = list(threads.map(guess, range(workers)))
    assert sorted(codes) == ["LOGIN_FAILED"] * 10 + ["TOO_MANY_ATTEMPTS"] * 6


@pytest.mark.parametrize(
    "origin", [None, "https://evil.example", "null", "https://ui.example.evil"]
)
@pytest.mark.parametrize("path", ["/v1/auth/login", "/v1/auth/logout"])
def test_cross_site_changes_are_refused(api: Api, origin: str | None, path: str) -> None:
    user = api.add_user()
    token = api.log_in(user)
    body = {"email": user.email, "password": PASSWORD}
    request = api.client.build_request("POST", path, json=body, headers=api.cookie(token))
    del request.headers["origin"]
    if origin:
        request.headers["origin"] = origin
    refused = api.client.send(request)
    assert (refused.status_code, code(refused)) == (403, "ORIGIN_REFUSED")
    assert "set-cookie" not in refused.headers
    assert api.me(token).status_code == 200


@pytest.mark.parametrize(
    "body",
    [
        b"{",
        b"[]",
        b"\xff\xfe",
        b'{"email": "a\\u0000@example.com", "password": "planted-secret"}',
        b'{"email": "a@example.com", "password": "\\ud800planted-secret"}',
        b'{"email": "\\ud800@example.com", "password": "planted-secret"}',
        b'{"email": "a@example.com", "password": "planted-secret", "role": "admin"}',
        b'{"email": "a@example.com", "password": ["planted-secret"]}',
        b'{"email": "a@example.com", "password": "' + b"planted-secret" * 20 + b'"}',
    ],
)
def test_malformed_login_is_refused_without_repeating_it(api: Api, body: bytes) -> None:
    response = api.client.post(
        "/v1/auth/login", content=body, headers={"Content-Type": "application/json"}
    )
    assert response.status_code in (400, 422)
    assert code(response) in ("BAD_REQUEST", "VALIDATION_FAILED")
    assert "planted-secret" not in response.text
