from datetime import UTC, datetime, timedelta
from uuid import UUID

from cybertrace.core.clock import Clock, SystemClock
from cybertrace.core.ids import IdGenerator, RandomIds

NOON = datetime(2026, 12, 23, 12, tzinfo=UTC)
FIXED_ID = UUID("00000000-0000-4000-8000-000000000001")


class FixedClock:
    def now(self) -> datetime:
        return NOON


class FixedIds:
    def new_id(self) -> UUID:
        return FIXED_ID


def stamp(clock: Clock, ids: IdGenerator) -> tuple[datetime, UUID]:
    return clock.now(), ids.new_id()


def test_system_clock_is_utc_and_current() -> None:
    now = SystemClock().now()
    assert now.utcoffset() == timedelta(0)
    assert abs(datetime.now(UTC) - now) < timedelta(seconds=5)


def test_random_ids_are_distinct_version_4() -> None:
    ids = RandomIds()
    first, second = ids.new_id(), ids.new_id()
    assert first != second
    assert first.version == 4


def test_tests_can_replace_both() -> None:
    assert stamp(FixedClock(), FixedIds()) == (NOON, FIXED_ID)
