from uuid import UUID

from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncConnection

from cybertrace.core.browser import origin_of
from cybertrace.core.errors import AppError
from cybertrace.core.paging import Page, PageRequest
from cybertrace.db import audit
from cybertrace.db.errors import sqlstate
from cybertrace.db.idempotency import Reply, RequestKey, run_once
from cybertrace.domains.auth.service import Caller
from cybertrace.domains.cases import service as cases
from cybertrace.domains.cases.schemas import Case
from cybertrace.domains.connections import service as connections
from cybertrace.domains.conversations import threads
from cybertrace.domains.engagements import repo
from cybertrace.domains.engagements.schemas import (
    Engagement,
    EngagementCommand,
    NewEngagement,
    NewRoute,
)


async def list_engagements(caller: Caller, case_id: UUID, page: PageRequest) -> Page[Engagement]:
    async with caller.case_transaction(case_id) as connection:
        await cases.readable_case(connection, case_id)
        return await repo.list_all(connection, case_id, page)


async def check_scope(connection: AsyncConnection, case: Case, new: NewEngagement) -> None:
    """Refuse an engagement that could never be approved, or that mixes real and simulated data."""
    participant = await cases.get_participant(connection, case.case_id, new.participant_id)
    if participant.revoked_at:
        raise AppError("INVALID_TRANSITION", "This participant has withdrawn consent.")
    account = await connections.get_connection(connection, new.connection_id)
    if account.auth_state == "DISCONNECTED":
        raise AppError("INVALID_TRANSITION", "This connection is disconnected.")
    # A simulation case may use an external model, so it must never hold a real conversation.
    if (case.workspace == "simulation") != (account.environment == "simulated"):
        raise AppError(
            "INVALID_TRANSITION", "A simulation case uses simulated connections, and no other case."
        )


async def create_engagement(
    caller: Caller, case_id: UUID, key: RequestKey, new: NewEngagement
) -> Reply:
    async with caller.case_transaction(case_id) as connection:
        case = await cases.writable_case(connection, case_id)

        async def work() -> Reply:
            await check_scope(connection, case, new)
            me = caller.me
            created = await repo.create(connection, me.tenant_id, case_id, me.user_id, new)
            await audit.log(connection, case_id, "engagement.create", "engagement", created)
            await audit.emit(
                connection,
                case_id,
                "engagement.changed",
                {"engagement_id": str(created), "mode": "PENDING", "epoch": 1},
            )
            return Reply.of(201, cases.found(await repo.find(connection, case_id, created)))

        return await run_once(connection, caller.me.user_id, "engagement.create", key, work)


async def run_command(
    caller: Caller, case_id: UUID, engagement_id: UUID, key: RequestKey, command: EngagementCommand
) -> Reply:
    async with caller.case_transaction(case_id) as connection:
        await cases.writable_case(connection, case_id)

        async def work() -> Reply:
            cases.found(await repo.find(connection, case_id, engagement_id))
            # Keys in the database are shared by all users, so each user's keys get a prefix.
            shared_key = f"{caller.me.user_id}:{key.key}"
            try:
                status = await repo.run_command(
                    connection, engagement_id, command, shared_key, key.request_sha256
                )
            except DBAPIError as error:
                if sqlstate(error) == "CT409":
                    raise AppError(
                        "EPOCH_CONFLICT", "This engagement changed. Reload and try again."
                    ) from error
                raise
            if command.command == "resume":
                await threads.answer_again(connection, case_id, engagement_id, status.epoch)
            return Reply.of(200, status)

        # The database function would answer a repeat with the current state, not the first result.
        return await run_once(connection, caller.me.user_id, "engagement.command", key, work)


def is_page_of(page: str, origin: str) -> bool:
    allowed = origin_of(origin)
    return len(page) <= 200 and allowed is not None and origin_of(page) == allowed


async def create_route(
    caller: Caller, case_id: UUID, engagement_id: UUID, key: RequestKey, new: NewRoute
) -> Reply:
    async with caller.case_transaction(case_id) as connection:
        await cases.writable_case(connection, case_id)

        async def work() -> Reply:
            cases.found(await repo.find(connection, case_id, engagement_id))
            await repo.lock(connection, engagement_id)  # Or a termination could miss the new route.
            engagement = cases.found(await repo.find(connection, case_id, engagement_id))
            if engagement.mode in ("TERMINATED", "EXPIRED"):
                raise AppError("INVALID_TRANSITION", "This engagement has ended.")
            used = await connections.get_connection(connection, engagement.connection_id)
            website = used.provider == "website"
            if website and not is_page_of(new.provider_thread_ref, used.account_ref):
                raise AppError(
                    "VALIDATION_FAILED",
                    "The thread of a website is a page on its own origin, up to 200 characters.",
                )
            route = await repo.create_route(
                connection, case_id, engagement, caller.me.user_id, new.provider_thread_ref
            )
            if website:  # Nothing comes in first, so the enquiry needs a thread to start in.
                await threads.open_thread(connection, route.route_id)
            await audit.log(connection, case_id, "route.create", "route", route.route_id)
            return Reply.of(201, route)

        return await run_once(connection, caller.me.user_id, "route.create", key, work)
