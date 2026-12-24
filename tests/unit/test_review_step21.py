"""Recovery checks must catch jobs that exhausted their retries."""

from unittest.mock import Mock

import pytest

from tests.drills.failures import ARRIVED, RECEIVED, settle
from tests.drills.stack import Investigator, Stack


def test_drill_settle_rejects_a_terminal_job_failure() -> None:
    def count(query: str, *_: object) -> int:
        if query in (ARRIVED, RECEIVED):
            return 1
        return int("DEAD_LETTER" in query)

    running = Mock(spec=Stack)
    running.count.side_effect = count
    me = Mock(spec=Investigator, stack=running)
    with pytest.raises(AssertionError):
        settle(me, 1)
