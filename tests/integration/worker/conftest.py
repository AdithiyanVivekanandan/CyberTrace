import pytest

from tests.conftest import PostgresServer
from tests.integration.evidence import relay_all
from tests.integration.worker.harness import forget_jobs


@pytest.fixture(autouse=True)
def only_own_jobs(migrated_server: PostgresServer) -> None:
    """Other tests leave events and jobs behind. A worker here would answer them."""
    relay_all(migrated_server)
    forget_jobs(migrated_server)
