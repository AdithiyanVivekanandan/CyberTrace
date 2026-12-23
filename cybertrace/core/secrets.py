"""Reads provider secrets from files, such as Docker secrets. The database holds only their name."""

import re
from pathlib import Path
from typing import Literal

from pydantic import SecretStr

NAME = re.compile(r"[a-z][a-z0-9_]{0,63}")
MAX_BYTES = 4_096
Purpose = Literal["token", "webhook", "verify"]


class SecretStore:
    """A connection with secret_ref shop_bot uses the files shop_bot_token and shop_bot_webhook.

    webhook is what signs deliveries; Meta also needs shop_bot_verify for its address check.
    """

    def __init__(self, folder: Path) -> None:
        self.folder = folder

    def read(self, secret_ref: str | None, purpose: Purpose) -> SecretStr | None:
        """The secret, or nothing if it has not been stored."""
        if secret_ref is None or not NAME.fullmatch(secret_ref):
            return None
        try:
            with (self.folder / f"{secret_ref}_{purpose}").open("rb") as file:
                value = file.read(MAX_BYTES).decode().strip()
        except (FileNotFoundError, UnicodeDecodeError):
            return None
        return SecretStr(value) if value else None
