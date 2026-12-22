"""A real API process in a thread, against a real database and the real runtime logins."""

import asyncio
import socket
import threading
import time
from collections.abc import AsyncIterator, Iterator
from dataclasses import dataclass
from uuid import UUID, uuid4

import httpx
import psycopg
import pytest
import uvicorn
from fastapi import APIRouter, FastAPI, Request
from fastapi.responses import JSONResponse, StreamingResponse
from sqlalchemy import text

from cybertrace.api.app import create_app
from cybertrace.api.dependencies import SESSION_COOKIE, CurrentCaller, IdempotencyKey
from cybertrace.core.config import ApiSettings
from cybertrace.core.passwords import hash_password
from cybertrace.db.idempotency import Reply, run_once
from cybertrace.db.logins import Database
from tests.conftest import PostgresServer

ORIGIN = "https://ui.example"
PASSWORD = "correct horse battery"  # noqa: S105 - a fake password for the test user
PASSWORD_HASH = hash_password(PASSWORD)
test_routes = APIRouter(include_in_schema=False)


@test_routes.post("/test/cases/{case_ref}")
async def create_case(
    case_ref: str, caller: CurrentCaller, key: IdempotencyKey, fail: bool = False
) -> JSONResponse:
    """Stands in for the case API of step 06."""
    async with caller.transaction() as connection:

        async def work() -> Reply:
            case_id = uuid4()
            await connection.execute(
                text("SELECT control.create_case(:id, :ref, 'x', NULL, 'live', NULL)"),
                {"id": case_id, "ref": case_ref},
            )
            if fail:
                raise RuntimeError("planted-secret")
            return Reply(201, {"case_id": str(case_id)})

        reply = await run_once(connection, caller.me.user_id, "case.create", key, work)
    return JSONResponse(reply.body, reply.status)


@test_routes.api_route("/test/raise/{state}", methods=["GET", "POST"])
async def raise_state(state: str, caller: CurrentCaller) -> None:
    async with caller.transaction() as connection:
        await connection.execute(
            text(
                "DO $$ BEGIN RAISE EXCEPTION 'planted-secret in control.users'"
                f" USING ERRCODE = '{state}'; END $$"
            )
        )


@test_routes.get("/test/hidden-table")
async def hidden_table(caller: CurrentCaller) -> None:
    async with caller.transaction() as connection:
        await connection.execute(text("SELECT * FROM control.sessions"))


@test_routes.post("/test/lost-before-commit/{case_ref}")
async def lost_before_commit(case_ref: str, request: Request, caller: CurrentCaller) -> str:
    """Everything works until the commit, because the connection is gone by then."""
    async with caller.transaction() as connection:
        await connection.execute(
            text("SELECT control.create_case(:id, :ref, 'x', NULL, 'live', NULL)"),
            {"id": uuid4(), "ref": case_ref},
        )
        pid = (await connection.execute(text("SELECT pg_backend_pid()"))).scalar_one()
        await asyncio.to_thread(request.app.state.end_connection, pid)
    return "saved"


@test_routes.get("/test/stream")
async def stream(caller: CurrentCaller) -> StreamingResponse:
    async def lines() -> AsyncIterator[str]:
        async with caller.transaction() as connection:
            await connection.execute(text("SELECT 1"))
        yield f"{caller.engine.pool.checkedout()}\n"  # type: ignore[attr-defined]

    return StreamingResponse(lines())


@dataclass(frozen=True)
class User:
    user_id: UUID
    email: str


class Api:
    def __init__(self, base_url: str, database: PostgresServer) -> None:
        self.client = httpx.Client(base_url=base_url, headers={"Origin": ORIGIN}, timeout=20)
        self.database = database

    def admin(self) -> psycopg.Connection:
        return self.database.connect_as_superuser(Database.CASE)

    def add_user(self) -> User:
        tenant, user = uuid4(), uuid4()
        email = f"{user}@example.com"
        with self.admin() as admin:
            admin.execute(
                "INSERT INTO control.tenants (tenant_id, name) VALUES (%s, %s)",
                (tenant, str(tenant)),
            )
            admin.execute(
                "INSERT INTO control.users"
                " (user_id, tenant_id, email, display_name, password_hash, role)"
                " VALUES (%s, %s, %s, 'Test User', %s, 'investigator')",
                (user, tenant, email, PASSWORD_HASH),
            )
        return User(user, email)

    def try_login(
        self, email: str, password: str = PASSWORD, cookie: str | None = None
    ) -> httpx.Response:
        body = {"email": email, "password": password}
        return self.client.post("/v1/auth/login", json=body, headers=self.cookie(cookie))

    def log_in(self, user: User) -> str:
        """Return the session token. The client keeps no cookies, because this is plain HTTP."""
        response = self.try_login(user.email)
        assert response.status_code == 204, response.text
        self.client.cookies.clear()
        return response.headers["set-cookie"].split(";")[0].removeprefix(f"{SESSION_COOKIE}=")

    @staticmethod
    def cookie(token: str | None) -> dict[str, str]:
        return {"Cookie": f"{SESSION_COOKIE}={token}"} if token else {}

    def me(self, token: str | None) -> httpx.Response:
        return self.client.get("/v1/me", headers=self.cookie(token))


@pytest.fixture(scope="session")
def api_app(migrated_server: PostgresServer) -> FastAPI:
    app = create_app(ApiSettings(allowed_origins=[ORIGIN]), migrated_server.settings())
    app.include_router(test_routes)

    def end_connection(pid: int) -> None:
        with migrated_server.connect_as_superuser() as admin:
            admin.execute("SELECT pg_terminate_backend(%s, 5000)", (pid,))

    app.state.end_connection = end_connection
    return app


@pytest.fixture(scope="session")
def api_url(api_app: FastAPI) -> Iterator[str]:
    with socket.create_server(("127.0.0.1", 0)) as listener:
        server = uvicorn.Server(uvicorn.Config(api_app, log_config=None, access_log=False))
        thread = threading.Thread(target=server.run, args=([listener],))
        thread.start()
        deadline = time.monotonic() + 20
        while not server.started and thread.is_alive() and time.monotonic() < deadline:
            time.sleep(0.02)
        assert server.started
        yield f"http://127.0.0.1:{listener.getsockname()[1]}"
        server.should_exit = True
        thread.join(timeout=20)
        assert not thread.is_alive()


@pytest.fixture
def api(api_url: str, migrated_server: PostgresServer) -> Iterator[Api]:
    with migrated_server.connect_as_superuser(Database.CASE) as admin:
        admin.execute("DELETE FROM control.login_attempts")
    api = Api(api_url, migrated_server)
    yield api
    api.client.close()
