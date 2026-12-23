"""What an investigator sees of the findings, and their decisions on them.

A review is one transaction: the review row, the new state, the audit entry and the live update.
"""

from uuid import UUID

from cybertrace_contracts.agents import Assertion
from pydantic import TypeAdapter
from sqlalchemy.ext.asyncio import AsyncConnection

from cybertrace.core.errors import AppError
from cybertrace.core.paging import Page, PageRequest
from cybertrace.db import audit, jobs
from cybertrace.db.idempotency import Reply, RequestKey, run_once
from cybertrace.domains.auth.service import Caller
from cybertrace.domains.cases import rules
from cybertrace.domains.cases import service as cases
from cybertrace.domains.intelligence import dashboard_repo as repo
from cybertrace.domains.intelligence.dashboard_repo import LinkVersion, Reviewed
from cybertrace.domains.intelligence.schemas import (
    Assessment,
    Link,
    LinkReview,
    Match,
    NewRemark,
    Observation,
    ObservationFilter,
    ObservationReview,
    Profile,
    Remark,
    RemarkFilter,
    Span,
)

STATES = {"accept": "ACCEPTED", "reject": "REJECTED", "defer": "DEFERRED", "correct": "SUPERSEDED"}
ASSERTIONS = TypeAdapter(list[Assertion])
OPEN = ("PENDING", "DEFERRED")  # 01 section 11: only these can be accepted, rejected or deferred.


async def list_observations(
    caller: Caller, case_id: UUID, wanted: ObservationFilter
) -> Page[Observation]:
    async with caller.case_transaction(case_id) as connection:
        await cases.readable_case(connection, case_id)
        environment = rules.environment(await rules.case_rules(connection, case_id))
        return await repo.list_observations(connection, case_id, wanted, environment)


async def require_observation(
    connection: AsyncConnection, case_id: UUID, observation_id: UUID
) -> None:
    await cases.readable_case(connection, case_id)
    if not await repo.has_target(connection, case_id, "observation", observation_id):
        raise AppError("NOT_FOUND", "Not found.")


async def list_spans(caller: Caller, case_id: UUID, observation_id: UUID) -> list[Span]:
    async with caller.case_transaction(case_id) as connection:
        await require_observation(connection, case_id, observation_id)
        return await repo.spans(connection, case_id, observation_id)


async def list_matches(caller: Caller, case_id: UUID, observation_id: UUID) -> list[Match]:
    async with caller.case_transaction(case_id) as connection:
        await require_observation(connection, case_id, observation_id)
        return await repo.matches(connection, observation_id)


async def list_links(caller: Caller, case_id: UUID, page: PageRequest) -> Page[Link]:
    async with caller.case_transaction(case_id) as connection:
        await cases.readable_case(connection, case_id)
        return await repo.list_links(connection, case_id, page)


async def list_assessments(caller: Caller, case_id: UUID, page: PageRequest) -> Page[Assessment]:
    async with caller.case_transaction(case_id) as connection:
        await cases.readable_case(connection, case_id)
        return await repo.list_assessments(connection, case_id, page)


async def get_profile(caller: Caller, case_id: UUID, account_id: UUID) -> Profile:
    async with caller.case_transaction(case_id) as connection:
        await cases.readable_case(connection, case_id)
        row = cases.found(await repo.latest_profile(connection, case_id, account_id))
    return Profile.model_validate(
        row.model_dump() | {"assertions": ASSERTIONS.validate_json(row.assertions)}
    )


def check_reviewable(found: Reviewed, expected: str, decision: str) -> None:
    """Of two reviewers, the second is told that the first got there."""
    if not found.current or found.state != expected:
        raise AppError("CONFLICT", "Someone else changed this. Reload and try again.")
    if found.state == "SUPERSEDED":
        raise AppError("INVALID_TRANSITION", "This was replaced by a newer version.")
    if decision != "correct" and found.state not in OPEN:
        raise AppError("INVALID_TRANSITION", "This has already been decided.")


async def review_observation(
    caller: Caller,
    case_id: UUID,
    observation_id: UUID,
    key: RequestKey,
    review: ObservationReview,
) -> Reply:
    async with caller.case_transaction(case_id) as connection:
        await cases.writable_case(connection, case_id)

        async def work() -> Reply:
            found = cases.found(await repo.lock_observation(connection, case_id, observation_id))
            check_reviewable(found, review.expected_state, review.decision)
            corrected_id = None
            if review.corrected:
                corrected_id = await repo.correct_observation(
                    connection, case_id, observation_id, review.corrected
                )
            state = STATES[review.decision]
            values = repo.review_values(
                case_id, caller.me.user_id, review.decision, review.rationale, key
            )
            recorded = await repo.record_observation_review(
                connection, values, observation_id, review, state, corrected_id
            )
            withdrawn: list[LinkVersion] = []
            if state in ("REJECTED", "SUPERSEDED"):
                withdrawn = await repo.withdraw_links(connection, case_id, observation_id)
            if state in ("REJECTED", "SUPERSEDED"):  # Links are compared again.
                await jobs.enqueue(
                    connection,
                    case_id,
                    "correlation",
                    f"correlation:review:{observation_id}:{state}",
                    {"observation_id": str(observation_id)},
                )
            # The audit entries and updates come after every row lock. They lock the counters of
            # the case, which a review of a link holds its row while waiting for.
            if corrected_id:
                await announce_observation(
                    connection, case_id, "observation.created", corrected_id, "ACCEPTED"
                )
            await audit.log(
                connection, case_id, "observation.review", "observation", observation_id
            )
            await announce_observation(
                connection, case_id, "observation.reviewed", observation_id, state
            )
            for link in withdrawn:
                await announce_link(connection, case_id, link.link_id, link.revision, "SUPERSEDED")
            return Reply.of(201, recorded)

        return await run_once(connection, caller.me.user_id, "observation.review", key, work)


async def announce_observation(
    connection: AsyncConnection, case_id: UUID, event_type: str, observation_id: UUID, state: str
) -> None:
    await audit.emit(
        connection,
        case_id,
        event_type,
        {"observation_id": str(observation_id), "review_state": state},
    )


async def announce_link(
    connection: AsyncConnection, case_id: UUID, link_id: UUID, revision: int, status: str
) -> None:
    await audit.log(connection, case_id, "link.review", "link", link_id)
    await audit.emit(
        connection,
        case_id,
        "link.reviewed",
        {"link_id": str(link_id), "revision": revision, "status": status},
    )


async def review_link(
    caller: Caller, case_id: UUID, link_id: UUID, key: RequestKey, review: LinkReview
) -> Reply:
    async with caller.case_transaction(case_id) as connection:
        await cases.writable_case(connection, case_id)

        async def work() -> Reply:
            found = cases.found(await repo.lock_link(connection, case_id, link_id, review.revision))
            check_reviewable(found, review.expected_status, review.decision)
            status = STATES[review.decision]
            values = repo.review_values(
                case_id, caller.me.user_id, review.decision, review.rationale, key
            )
            recorded = await repo.record_link_review(connection, values, link_id, review, status)
            await announce_link(connection, case_id, link_id, review.revision, status)
            return Reply.of(201, recorded)

        return await run_once(connection, caller.me.user_id, "link.review", key, work)


async def add_remark(caller: Caller, case_id: UUID, key: RequestKey, new: NewRemark) -> Reply:
    async with caller.case_transaction(case_id) as connection:
        await cases.writable_case(connection, case_id)

        async def work() -> Reply:
            if not await repo.has_target(connection, case_id, new.target_kind, new.target_id):
                raise AppError("NOT_FOUND", "Not found.")
            remark = await repo.insert_remark(connection, case_id, caller.me.user_id, new)
            await audit.log(connection, case_id, "remark.create", "remark", remark.remark_id)
            return Reply.of(201, remark)

        return await run_once(connection, caller.me.user_id, "remark.create", key, work)


async def list_remarks(caller: Caller, case_id: UUID, wanted: RemarkFilter) -> Page[Remark]:
    async with caller.case_transaction(case_id) as connection:
        await cases.readable_case(connection, case_id)
        return await repo.list_remarks(connection, case_id, wanted)
