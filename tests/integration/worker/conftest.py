import pytest

from tests.conftest import PostgresServer
from tests.integration.worker.harness import forget_jobs


@pytest.fixture(autouse=True)
def only_own_jobs(migrated_server: PostgresServer) -> None:
    forget_jobs(migrated_server)
