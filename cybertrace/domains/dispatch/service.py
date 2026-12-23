"""The investigator's side of sending. Nothing here sends: the dispatcher does."""

from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncConnection

from cybertrace.agents import safety
from cybertrace.core.errors import AppError
from cybertrace.core.paging import Page, PageRequest
from cybertrace.db import audit
from cybertrace.db.idempotency import Reply, RequestKey, run_once
from cybertrace.domains.auth.service import Caller
from cybertrace.domains.cases import service as cases
from cybertrace.domains.conversations import threads
from cybertrace.domains.dispatch import repo
from cybertrace.domains.dispatch.schemas import Dispatch, ManualReply, Reconciliation

# The system never asks for these, not even through a person.
NEVER_SENT = {"CREDENTIAL_REQUEST", "PAYMENT_REQUEST"}


async def list_dispatches(caller: Caller, case_id: UUID, page: PageRequest) -> Page[Dispatch]:
    async with caller.case_transaction(case_id) as connection:
        await cases.readable_case(connection, case_id)
        return await repo.list_all(connection, case_id, page)


async def send_by_hand(
    caller: Caller, case_id: UUID, thread_id: UUID, key: RequestKey, reply: ManualReply
) -> Reply:
    async with caller.case_transaction(case_id) as connection:
        await cases.writable_case(connection, case_id)

        async def work() -> Reply:
            state = cases.found(await threads.state_of(connection, thread_id))
            if state.epoch != reply.expected_epoch:
                raise AppError("EPOCH_CONFLICT", "This engagement changed. Reload and try again.")
            if state.mode not in ("ACTIVE", "MANUAL") or not state.reply_allowed:
                raise AppError("INVALID_TRANSITION", "Nothing may be sent in this state.")
            if NEVER_SENT & set(safety.problems(reply.text)):
                raise AppError(
                    "VALIDATION_FAILED", "A message may not ask for a secret code or money."
                )
            dispatch_id = await repo.queue_manual(
                connection,
                case_id,
                thread_id,
                state.engagement_id,
                caller.me.user_id,
                reply.text,
                state.epoch,
            )
            await record(connection, case_id, dispatch_id, "dispatch.manual", "QUEUED")
            return Reply.of(202, cases.found(await repo.find(connection, case_id, dispatch_id)))

        return await run_once(connection, caller.me.user_id, "dispatch.manual", key, work)


async def reconcile(
    caller: Caller, case_id: UUID, dispatch_id: UUID, key: RequestKey, found: Reconciliation
) -> Reply:
    async with caller.case_transaction(case_id) as connection:
        await cases.writable_case(connection, case_id)

        async def work() -> Reply:
            unsettled = cases.found(await repo.find(connection, case_id, dispatch_id))
            if not await repo.reconcile(connection, dispatch_id, caller.me.user_id, found):
                raise AppError("INVALID_TRANSITION", "Only an unknown send can be reconciled.")
            status = found.outcome.upper()
            await record(connection, case_id, dispatch_id, "dispatch.reconcile", status)
            # Messages that came in while the thread was held still have no answer.
            because = f"reconciled:{dispatch_id}"
            await threads.queue_reply(connection, case_id, unsettled.thread_id, because)
            return Reply.of(200, cases.found(await repo.find(connection, case_id, dispatch_id)))

        return await run_once(connection, caller.me.user_id, "dispatch.reconcile", key, work)


async def record(
    connection: AsyncConnection, case_id: UUID, dispatch_id: UUID, action: str, status: str
) -> None:
    await audit.log(connection, case_id, action, "dispatch", dispatch_id)
    await audit.emit(
        connection,
        case_id,
        "dispatch.updated",
        {"dispatch_id": str(dispatch_id), "status": status},
    )
