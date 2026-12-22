"""Which process logs in to which database, as which role. From section 2 and 6 of the design."""

from dataclasses import dataclass
from enum import StrEnum


class Database(StrEnum):
    EVIDENCE = "evidence_db"
    CASE = "case_db"

    @property
    def tree(self) -> str:
        """Name of the Alembic tree, and prefix of the login names."""
        return self.value.removesuffix("_db")


@dataclass(frozen=True)
class Login:
    process: str
    database: Database
    role: str
    pool_size: int
    statement_timeout_s: int
    idle_transaction_timeout_s: int = 10

    @property
    def name(self) -> str:
        return f"{self.database.tree}_{self.process}"

    @property
    def password_setting(self) -> str:
        return f"{self.name}_password"


LOGINS = (
    Login("api", Database.EVIDENCE, "ct_evidence_download", 2, 5),
    Login("api", Database.CASE, "ct_api", 10, 5),
    Login("capture", Database.EVIDENCE, "ct_capture", 5, 2),
    Login("capture", Database.CASE, "ct_capture_lookup", 2, 2),
    Login("relay", Database.EVIDENCE, "ct_relay", 2, 5),
    Login("relay", Database.CASE, "ct_relay", 2, 5),
    Login("worker", Database.EVIDENCE, "ct_evidence_reader", 2, 30, 30),
    Login("worker", Database.CASE, "ct_worker", 4, 30, 30),
    Login("dispatcher", Database.EVIDENCE, "ct_capture", 2, 5),
    Login("dispatcher", Database.CASE, "ct_dispatcher", 3, 5),
    Login("reconciler", Database.CASE, "ct_worker", 2, 30, 30),
    Login("seal", Database.EVIDENCE, "ct_seal", 2, 30, 30),
)
