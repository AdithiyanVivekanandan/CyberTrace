"""Snapshots, reports and their files: the requests of users and the two jobs of the worker."""

import hashlib
import json
from functools import partial
from uuid import UUID, uuid4

from cybertrace_contracts.agents import Link, Observation, ProfilingRequest, ProfilingResult

from cybertrace.core.errors import AppError
from cybertrace.core.paging import Page, PageRequest
from cybertrace.db import audit, jobs
from cybertrace.db.idempotency import Reply, RequestKey, run_once
from cybertrace.domains.auth.service import Caller
from cybertrace.domains.cases import service as cases
from cybertrace.domains.cases.rules import case_rules, environment
from cybertrace.domains.reports import document, render, repo
from cybertrace.domains.reports.document import Document
from cybertrace.domains.reports.schemas import ExportFile, JobAccepted, Report, Snapshot
from cybertrace.evidence.reader import MAX_EVENTS
from cybertrace.worker.failures import JobFailed
from cybertrace.worker.job import AgentRun, JobRun
from cybertrace.worker.tools import Tools

MAX_MESSAGES = 5_000
MAX_PROFILES = 20


async def list_snapshots(caller: Caller, case_id: UUID, page: PageRequest) -> Page[Snapshot]:
    async with caller.case_transaction(case_id) as connection:
        await cases.readable_case(connection, case_id)
        return await repo.list_snapshots(connection, case_id, page)


async def get_snapshot(caller: Caller, case_id: UUID, snapshot_id: UUID) -> Snapshot:
    async with caller.case_transaction(case_id) as connection:
        await cases.readable_case(connection, case_id)
        return cases.found(await repo.find_snapshot(connection, case_id, snapshot_id))


async def list_reports(caller: Caller, case_id: UUID, page: PageRequest) -> Page[Report]:
    async with caller.case_transaction(case_id) as connection:
        await cases.readable_case(connection, case_id)
        return await repo.list_reports(connection, case_id, page)


async def request_job(
    caller: Caller, case_id: UUID, key: RequestKey, job_type: str, snapshot_id: UUID | None
) -> Reply:
    """Queue the worker's part: a snapshot, or the files of a report of one."""
    action = f"{job_type}.request"
    async with caller.case_transaction(case_id) as connection:
        await cases.writable_case(connection, case_id)

        async def work() -> Reply:
            payload: dict[str, str | None] = {"user_id": str(caller.me.user_id)}
            if snapshot_id:
                found = cases.found(await repo.find_snapshot(connection, case_id, snapshot_id))
                payload["snapshot_id"] = str(found.snapshot_id)
            job_id = await jobs.enqueue(
                connection, case_id, job_type, f"{job_type}:{uuid4()}", payload
            )
            if job_id is None:
                raise AssertionError("a new work key cannot exist already")
            await audit.log(connection, case_id, action, "job", job_id)
            return Reply.of(202, JobAccepted(job_id=job_id))

        return await run_once(connection, caller.me.user_id, action, key, work)


def checked(export: ExportFile) -> ExportFile:
    """A file that is not the one that was made is never handed out."""
    if hashlib.sha256(export.content).digest() != export.sha256:
        raise AppError("INVALID_TRANSITION", "This export failed its digest check.")
    return export


async def download(caller: Caller, case_id: UUID, export_id: UUID) -> ExportFile:
    async with caller.case_transaction(case_id) as connection:
        await cases.readable_case(connection, case_id)
        export = cases.found(await repo.find_export(connection, case_id, export_id))
        await audit.log(connection, case_id, "export.download", "export", export_id)
    return checked(export)


async def release(caller: Caller, case_id: UUID, report_id: UUID, key: RequestKey) -> Reply:
    """Only the lead, only a final report, and only while its PDF is still the one that was made."""
    async with caller.case_transaction(case_id) as connection:
        case = await cases.writable_case(connection, case_id)
        if case.my_role != "lead":
            raise AppError("FORBIDDEN", "Only the lead of the case may release a report.")

        async def work() -> Reply:
            report = cases.found(await repo.find_report(connection, case_id, report_id))
            pdf = next((item for item in report.exports if item.format == "pdf"), None)
            if report.kind != "final" or report.released_at or pdf is None:
                raise AppError("INVALID_TRANSITION", "This report cannot be released.")
            export = checked(
                cases.found(await repo.find_export(connection, case_id, pdf.export_id))
            )
            await repo.release(
                connection, report, caller.me.user_id, export.export_id, export.sha256
            )
            await audit.log(connection, case_id, "report.release", "report", report_id)
            return Reply.of(
                200, cases.found(await repo.find_report(connection, case_id, report_id))
            )

        return await run_once(connection, caller.me.user_id, "report.release", key, work)


def inputs_of(found: Document, captured: list[tuple[UUID, str | None]]) -> list[Document]:
    """Every captured event of the case, whether it reached the case and was read for findings.

    One that the relay has not copied yet makes the snapshot incomplete.
    """
    copied = {UUID(message["event_id"]) for message in found["messages"]}
    inputs: list[Document] = [
        {
            "event_id": str(event_id),
            "sha256": sha256,
            "extraction_id": None,
            "state": "PENDING",
            "in_case_db": False,
        }
        for event_id, sha256 in captured
        if event_id not in copied
    ]
    for message in found["messages"]:
        state = "NOT_APPLICABLE"
        if message["extraction_id"]:
            state = "COMPLETE"
        elif message["sha256"] and message["routed"] != "none":
            state = "PENDING"
        kept = {key: message[key] for key in ("event_id", "sha256", "extraction_id")}
        inputs.append(kept | {"state": state, "in_case_db": True})
    return inputs


def profile_request(
    found: Document, snapshot_id: UUID, account_id: str, env: str
) -> ProfilingRequest | None:
    """One account's part of the frozen document. The agent can cite nothing else."""
    observations = [
        {name: item[name] for name in Observation.model_fields}
        for item in found["observations"]
        if item["account_id"] == account_id
        and item["review_state"] not in ("REJECTED", "SUPERSEDED")
    ][:2_000]
    if not observations:
        return None
    links = [
        {name: item[name] or "" for name in Link.model_fields}
        for item in found["links"]
        if account_id in (item["account_a"], item["account_b"]) and item["status"] != "REJECTED"
    ][:500]
    request = {
        "schema_version": "1",
        "environment": env,
        "snapshot_id": str(snapshot_id),
        "account_id": account_id,
        "observations": observations,
        "links": links,
    }
    return ProfilingRequest.model_validate_json(json.dumps(request))  # The IDs are text here.


async def take_snapshot(tools: Tools, run: JobRun) -> None:
    """Freeze the case, have each account profiled from the frozen content, store both."""
    snapshot_id = run.job.job_id
    # Read first: whatever is captured after this is later than the snapshot.
    captured = await tools.reader.events_of(run.case_id)
    async with run.read() as connection:
        found = await document.read(connection, run.case_id)
        rules = await case_rules(connection, run.case_id)
    messages = found["messages"]
    if len(messages) > MAX_MESSAGES:
        raise JobFailed("REPORT_TOO_LARGE")
    ids = [UUID(m["event_id"]) for m in messages if m["sha256"]]
    texts: dict[UUID, str | None] = {}
    for start in range(0, len(ids), MAX_EVENTS):
        chunk = ids[start : start + MAX_EVENTS]
        texts |= await tools.reader.read_texts(run.case_id, chunk, "report")
    for message in messages:
        message["text"] = texts.get(UUID(message["event_id"]))
    agent = tools.team.profiling
    runs: list[AgentRun[ProfilingResult]] = []
    profiles: list[Document] = []
    for account in found["accounts"][:MAX_PROFILES]:
        account_id = account["account_id"]
        request = profile_request(found, snapshot_id, str(account_id), environment(rules))
        if request is None:
            continue
        answer = await run.call_agent(
            agent.name, agent.version, partial(agent.run, request, tools.model, rules)
        )
        runs.append(answer)
        profiles.append({"account_id": account_id} | answer.result.model_dump(mode="json"))
    found["profiles"] = profiles
    inputs = inputs_of(found, captured)
    found["coverage_complete"] = all(item["state"] != "PENDING" for item in inputs)
    async with run.commit() as connection:
        user_id = UUID(str(run.job.payload["user_id"]))
        await repo.insert_snapshot(connection, run.case_id, snapshot_id, user_id, found, inputs)
        pinned: list[Document] = []
        for profile, answer in zip(profiles, runs, strict=True):
            version = await repo.insert_assessment(
                connection,
                run.case_id,
                UUID(profile["account_id"]),
                answer.run_id,
                snapshot_id,
                json.dumps(profile),
            )
            await answer.record(connection)
            account_id = profile["account_id"]
            pinned += [
                {"kind": "agent_run", "id": str(answer.run_id), "revision": 0},
                {"kind": "profile_version", "id": account_id, "revision": version},
            ]
        await repo.seal_snapshot(connection, run.case_id, snapshot_id, pinned)


async def write_report(tools: Tools, run: JobRun) -> None:
    """Every file of one report version, from the snapshot alone."""
    snapshot_id = UUID(str(run.job.payload["snapshot_id"]))
    user_id = UUID(str(run.job.payload["user_id"]))
    report_id = run.job.job_id
    async with run.read() as connection:
        found = await repo.document(connection, run.case_id, snapshot_id)
    records = {
        "pdf": render.as_pdf(found),
        "csv": render.as_csv(found),
        "xlsx": render.as_xlsx(found),
        "json": render.as_json(found),
    }
    files = [(f"report.{name}", data) for name, data in records.items()]
    events = [UUID(message["event_id"]) for message in found["messages"]]
    files += await tools.reader.originals(run.case_id, events, user_id)
    manifest = {
        "exported_at": found["frozen_at"],
        "sha256": {name: hashlib.sha256(data).hexdigest() for name, data in files},
    }
    listed = json.dumps(manifest, sort_keys=True, indent=1).encode()
    records["evidence_zip"] = render.fixed_zip([("manifest.json", listed), *files])
    async with run.commit() as connection:
        kind = "final" if found["coverage_complete"] else "partial_preview"
        await repo.insert_report(connection, run.case_id, report_id, snapshot_id, kind)
        for file_format, data in records.items():
            await repo.insert_export(connection, run.case_id, report_id, user_id, file_format, data)
        await audit.emit(connection, run.case_id, "report.ready", {"report_id": str(report_id)})
