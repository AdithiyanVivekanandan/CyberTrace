from uuid import uuid4

from cybertrace.db.logins import LOGINS, Database
from tests.conftest import PostgresServer, connect_login
from tests.integration.test_revision_4 import add_case


def test_activity_renews_full_session_idle_window(migrated_server: PostgresServer) -> None:
    case = add_case(migrated_server)
    token = uuid4().bytes * 2
    login = next(item for item in LOGINS if item.name == "case_api")
    with migrated_server.connect_as_superuser(Database.CASE) as admin:
        admin.execute(
            "INSERT INTO control.sessions "
            "(token_sha256, user_id, created_at, last_seen_at, idle_timeout, expires_at) "
            "SELECT %s, created_by, now()-interval '2 minutes', now()-interval '45 seconds', "
            "interval '30 minutes', now()+interval '2 hours' FROM control.cases WHERE case_id=%s",
            (token, case),
        )
        with connect_login(migrated_server, login) as api:
            assert api.execute(
                "SELECT user_id FROM control.resolve_session(%s)", (token,)
            ).fetchone()
        remaining = admin.execute(
            "SELECT last_seen_at + idle_timeout > now()+interval '29 minutes 30 seconds' "
            "FROM control.sessions WHERE token_sha256=%s",
            (token,),
        ).fetchone()
        assert remaining == (True,)
