import pytest

from tests.conftest import PostgresServer
from tests.integration.dispatch.harness import forget_sends


@pytest.fixture(autouse=True)
def only_own_sends(migrated_server: PostgresServer) -> None:
    forget_sends(migrated_server)
