"""Creates tenants and users, and checks connections, with the migration login.

python -m cybertrace.admin create-tenant "Demo unit"
python -m cybertrace.admin create-user --tenant "Demo unit" --email a@example.com --name Asha \
    --role investigator
python -m cybertrace.admin check-connection <connection_id>
python -m cybertrace.admin check-connection <connection_id> --webhook-url https://.../hooks/<id>
"""

import argparse
import asyncio
import getpass
import re
import sys
import warnings
from uuid import UUID, uuid4

import psycopg

from cybertrace.connectors.base import AccountStatus
from cybertrace.connectors.registry import Connectors
from cybertrace.connectors.telegram import TelegramConnector, TelegramError
from cybertrace.core.config import CaptureSettings, DatabaseSettings, SettingsError
from cybertrace.core.http import create_http_client
from cybertrace.core.passwords import hash_password
from cybertrace.core.secrets import SecretStore
from cybertrace.db.errors import MigrationError
from cybertrace.db.logins import Database
from cybertrace.db.migrate import connect
from cybertrace.domains.connections.schemas import CapabilityState, Operation

EMAIL = re.compile(r"[^@\s]+@[^@\s]+")
MIN_PASSWORD, MAX_PASSWORD = 12, 200


class AdminError(Exception):
    """The command was refused. The message is for the operator."""


def ask_password() -> str:
    """Read the password twice from the terminal, never from an argument and never shown."""
    with warnings.catch_warnings():
        warnings.simplefilter("error", getpass.GetPassWarning)
        try:
            password = getpass.getpass("Password: ")
            repeated = getpass.getpass("Repeat it: ")
        except (getpass.GetPassWarning, EOFError):
            raise AdminError("Run this in a terminal, so the password can be typed.") from None
    if password != repeated:
        raise AdminError("The two passwords are different.")
    if not MIN_PASSWORD <= len(password) <= MAX_PASSWORD:
        raise AdminError(f"Use {MIN_PASSWORD} to {MAX_PASSWORD} characters.")
    return password


def create_tenant(connection: psycopg.Connection, name: str) -> None:
    if not name.strip():
        raise AdminError("The tenant needs a name.")
    try:
        connection.execute(
            "INSERT INTO control.tenants (tenant_id, name) VALUES (%s, %s)", (uuid4(), name)
        )
    except psycopg.errors.UniqueViolation:
        raise AdminError("A tenant with this name exists already.") from None


def create_user(
    connection: psycopg.Connection, tenant: str, email: str, name: str, role: str
) -> None:
    if not EMAIL.fullmatch(email) or len(email) > 254:
        raise AdminError("This is not an email address.")
    found = connection.execute(
        "SELECT tenant_id FROM control.tenants WHERE name = %s", (tenant,)
    ).fetchone()
    if not found:
        raise AdminError("There is no tenant with this name.")
    password_hash = hash_password(ask_password())
    try:
        connection.execute(
            "INSERT INTO control.users"
            " (user_id, tenant_id, email, display_name, password_hash, role)"
            " VALUES (%s, %s, %s, %s, %s, %s)",
            (uuid4(), found[0], email.lower(), name, password_hash, role),
        )
    except psycopg.errors.UniqueViolation:
        raise AdminError("A user with this email exists already.") from None


async def ask_platform(
    provider: str, secret_ref: str | None, account_ref: str, webhook_url: str | None
) -> tuple[AccountStatus, dict[Operation, CapabilityState]]:
    settings = CaptureSettings.load()
    async with create_http_client() as http:
        connectors = Connectors(http, SecretStore(settings.secrets_dir), settings.telegram_api_url)
        connector = connectors.open(provider, secret_ref)
        if connector is None:
            raise AdminError(f"There is no connector for {provider} yet.")
        status = await connector.status()
        if webhook_url and find_problem(status, account_ref) is None:
            if not isinstance(connector, TelegramConnector):
                raise AdminError("Only a Telegram connection has a webhook to set.")
            await connector.set_webhook(webhook_url)
        return status, connector.capabilities()


def find_problem(status: AccountStatus, account_ref: str) -> str | None:
    if not status.working:
        return status.error_code or "NO_SECRET"
    if status.account_refs and account_ref.lstrip("@").lower() not in status.account_refs:
        return "OTHER_ACCOUNT"
    return None


def check_connection(
    connection: psycopg.Connection, connection_id: UUID, webhook_url: str | None
) -> None:
    """Ask the platform whose account this is, and record the answer.

    This proves the secret and the account. Only a recorded round trip proves that it is live.
    """
    row = connection.execute(
        "SELECT provider, secret_ref, account_ref, auth_state FROM channel.connections"
        " WHERE connection_id = %s",
        (connection_id,),
    ).fetchone()
    if not row:
        raise AdminError("There is no such connection.")
    provider, secret_ref, account_ref, auth_state = row
    if auth_state == "DISCONNECTED":
        raise AdminError("This connection was disconnected. Add a new one.")
    try:
        status, capabilities = asyncio.run(
            ask_platform(provider, secret_ref, account_ref, webhook_url)
        )
    except TelegramError as error:
        raise AdminError(f"The webhook was not set: {error.code}") from None
    problem = find_problem(status, account_ref)
    working = "SIMULATED" if provider == "simulated" else "CONNECTED"
    with connection.transaction():
        connection.execute(
            "INSERT INTO channel.verification_runs (run_id, connection_id, kind, result, detail)"
            " VALUES (%s, %s, 'identity', %s, %s)",
            (uuid4(), connection_id, "fail" if problem else "pass", problem),
        )
        connection.execute(
            "UPDATE channel.connections SET auth_state = %s, last_error = %s,"
            " last_checked_at = now() WHERE connection_id = %s",
            ("ERROR" if problem else working, problem, connection_id),
        )
        for operation, state in capabilities.items():
            connection.execute(
                "INSERT INTO channel.capabilities (connection_id, operation, state)"
                " VALUES (%s, %s, %s)"
                " ON CONFLICT (connection_id, operation) DO UPDATE SET state = EXCLUDED.state",
                (connection_id, operation, state),
            )
    if problem:
        raise AdminError(f"The connection does not work: {problem}")


def read_arguments() -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="python -m cybertrace.admin")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("create-tenant").add_argument("name")
    user = commands.add_parser("create-user")
    for option in ("--tenant", "--email", "--name"):
        user.add_argument(option, required=True)
    user.add_argument("--role", required=True, choices=["investigator", "supervisor", "admin"])
    check = commands.add_parser("check-connection")
    check.add_argument("connection_id", type=UUID)
    check.add_argument("--webhook-url")
    return parser.parse_args()


def main() -> None:
    options = read_arguments()
    try:
        with connect(DatabaseSettings.load(), Database.CASE, Database.CASE) as connection:
            if options.command == "create-tenant":
                create_tenant(connection, options.name)
            elif options.command == "check-connection":
                check_connection(connection, options.connection_id, options.webhook_url)
            else:
                create_user(connection, options.tenant, options.email, options.name, options.role)
    except (AdminError, MigrationError, SettingsError) as error:
        sys.stderr.write(f"{error}\n")
        sys.exit(1)
    sys.stdout.write("Checked.\n" if options.command == "check-connection" else "Created.\n")


if __name__ == "__main__":
    main()
