from cybertrace_contracts.names import ErrorCode
from pydantic import JsonValue


class AppError(Exception):
    """A refusal that the user may see. The message must hold no SQL, table name or secret."""

    def __init__(
        self, code: ErrorCode, message: str, details: dict[str, JsonValue] | None = None
    ) -> None:
        super().__init__(code)
        self.code = code
        self.message = message
        self.details = details or {}
