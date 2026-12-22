from tests.conftest import PostgresServer


def test_server_is_a_fresh_postgres_16(postgres_server: PostgresServer) -> None:
    with postgres_server.connect_as_superuser() as connection:
        version = connection.execute("SELECT current_setting('server_version_num')::int").fetchone()
        databases = connection.execute(
            "SELECT datname, pg_encoding_to_char(encoding), datcollate, datctype"
            " FROM pg_database WHERE NOT datistemplate"
        ).fetchall()
    assert version is not None
    assert version[0] // 10000 == 16
    assert databases == [("postgres", "UTF8", "C.UTF-8", "C.UTF-8")]


def test_server_details_hide_the_password(postgres_server: PostgresServer) -> None:
    assert postgres_server.superuser_password not in repr(postgres_server)
