"""Creates tenants and users with the migration login.

python -m cybertrace.admin create-tenant "Demo unit"
python -m cybertrace.admin create-user --tenant "Demo unit" --email a@example.com --name Asha \
    --role investigator
"""

import argparse
import getpass
import re
import sys
import warnings
from uuid import uuid4

import psycopg

from cybertrace.core.config import DatabaseSettings, SettingsError
from cybertrace.core.passwords import hash_password
from cybertrace.db.errors import MigrationError
from cybertrace.db.logins import Database
from cybertrace.db.migrate import connect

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


def read_arguments() -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="python -m cybertrace.admin")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("create-tenant").add_argument("name")
    user = commands.add_parser("create-user")
    for option in ("--tenant", "--email", "--name"):
        user.add_argument(option, required=True)
    user.add_argument("--role", required=True, choices=["investigator", "supervisor", "admin"])
    return parser.parse_args()


def main() -> None:
    options = read_arguments()
    try:
        with connect(DatabaseSettings.load(), Database.CASE, Database.CASE) as connection:
            if options.command == "create-tenant":
                create_tenant(connection, options.name)
            else:
                create_user(connection, options.tenant, options.email, options.name, options.role)
    except (AdminError, MigrationError, SettingsError) as error:
        sys.stderr.write(f"{error}\n")
        sys.exit(1)
    sys.stdout.write("Created.\n")


if __name__ == "__main__":
    main()
