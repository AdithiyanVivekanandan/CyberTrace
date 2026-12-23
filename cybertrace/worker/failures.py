"""Turns any error into a code that is safe to store, log and keep in a checkpoint."""

from pydantic import ValidationError

from cybertrace.db.errors import sqlstate
from cybertrace.evidence.reader import EvidenceError, EvidenceMismatchError
from cybertrace.gateway.client import InvalidOutputError
from cybertrace.gateway.schemas import GatewayError


class JobFailed(Exception):
    """This attempt is over. The message is the code alone, never anything an input said."""

    def __init__(self, code: str, permanent: bool = False) -> None:
        super().__init__(code)
        self.code = code
        self.permanent = permanent


def failure(error: BaseException) -> JobFailed:
    if isinstance(error, JobFailed):
        return error
    if isinstance(error, TimeoutError):
        return JobFailed("TIMEOUT")
    if isinstance(error, GatewayError):
        return JobFailed(error.code)
    if isinstance(error, InvalidOutputError | ValidationError | ValueError):
        return JobFailed("INVALID_OUTPUT")
    if isinstance(error, EvidenceError):
        code = "EVIDENCE_MISMATCH" if isinstance(error, EvidenceMismatchError) else "NO_EVIDENCE"
        return JobFailed(code, permanent=True)
    if isinstance(error, Exception):
        return JobFailed(sqlstate(error) or type(error).__name__)
    return JobFailed("ERROR")


def run_outcome(code: str) -> str:
    """The outcome of an agent call, as work.agent_runs knows it."""
    if code == "TIMEOUT":
        return "timeout"
    return "invalid_output" if code == "INVALID_OUTPUT" else "error"
