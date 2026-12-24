"""The correlation job: the same value in two accounts becomes one link for a person to review.

It compares the whole case each time, so a run that follows a correction or a rejection also
retires what no longer holds. A shared value is a lead. It never says who anyone is.
"""

from collections import defaultdict
from collections.abc import Sequence
from functools import partial
from itertools import combinations
from uuid import UUID

from cybertrace_contracts.agents import IntelligenceRequest, Relation
from pydantic import JsonValue
from sqlalchemy.ext.asyncio import AsyncConnection

from cybertrace.db import audit
from cybertrace.domains.cases.rules import case_rules, environment
from cybertrace.domains.intelligence import correlate_repo as repo
from cybertrace.domains.intelligence.correlate_repo import Candidate, Finding
from cybertrace.worker.failures import JobFailed
from cybertrace.worker.job import AgentRun, JobRun
from cybertrace.worker.tools import Tools

RULE_VERSION = "1"
# Names, places and products are too common to link two accounts.
RELATIONS = {
    "phone": "shared_contact_claim",
    "email": "shared_contact_claim",
    "telegram_id": "shared_contact_claim",
    "whatsapp_id": "shared_contact_claim",
    "upi_id": "shared_payment_identifier",
    "bank_account": "shared_payment_identifier",
    "crypto_address": "shared_payment_identifier",
    "url": "shared_infrastructure",
    "domain": "shared_infrastructure",
    "profile_url": "shared_infrastructure",
    "handle": "shared_mention",
    "organization": "shared_mention",
    "related_person": "shared_mention",
    "scheme": "shared_mention",
}
SIMILAR_TYPES = ("upi_id", "email", "domain", "handle")
SIMILARITY = 0.6  # Measured in the database design, section 12.
# A value that this many accounts share says nothing about any two of them.
MAX_ACCOUNTS = 10
MAX_LINKS = 500
CLAIMS = {"shared_contact_claim", "shared_payment_identifier"}


Holders = defaultdict[tuple[str, str], defaultdict[UUID, set[UUID]]]


def similar(
    holders: Holders, common: set[tuple[str, str]], alike: Sequence[tuple[str, str, str]]
) -> list[Candidate]:
    """A hint for each two accounts whose values look alike."""
    links = []
    for kind, one, other in alike:
        if (kind, one) in common or (kind, other) in common:
            continue
        for first, mine in holders[kind, one].items():
            for second, theirs in holders[kind, other].items():
                if first != second:
                    a, b = sorted((first, second))
                    why = f"Two {kind} values look alike. This is a hint, not a match."
                    value = f"{one} ~ {other}"
                    supports = frozenset(mine | theirs)
                    link = (a, b, "similar_identifier", kind, value, "weak", why, supports)
                    links.append(Candidate(*link))
    return links


def exact_and_similar(
    found: Sequence[Finding], alike: Sequence[tuple[str, str, str]]
) -> tuple[list[Candidate], int]:
    """The links these findings support, and how many values or pairs a limit left out."""
    holders: Holders = defaultdict(lambda: defaultdict(set))
    for item in found:
        if item.obs_type in RELATIONS:
            holders[item.obs_type, item.value][item.account_id].add(item.observation_id)
    common = {key for key, accounts in holders.items() if len(accounts) > MAX_ACCOUNTS}
    links: list[Candidate] = []
    for (kind, value), accounts in sorted(holders.items()):
        if (kind, value) in common:
            continue
        for a, b in combinations(sorted(accounts), 2):
            why = f"Both accounts stated the same {kind}."
            supports = frozenset(accounts[a] | accounts[b])
            links.append(Candidate(a, b, RELATIONS[kind], kind, value, "exact", why, supports))
    links += similar(holders, common, alike)
    over = max(len(links) - MAX_LINKS, 0)
    return links[:MAX_LINKS], len(common) + over


def from_agent(
    relations: Sequence[Relation], eligible: set[UUID], standing: set[UUID]
) -> list[Candidate]:
    """Member 4's relations that the rules of evidence allow. The others are dropped."""
    links = []
    for relation in relations:
        cited = frozenset(relation.observation_ids)
        a, b = sorted((relation.account_a, relation.account_b))
        kind = relation.relation_type
        if (
            # A finding rejected while the agent worked takes the whole relation with it.
            not cited <= standing
            or (a == b and kind != "contradiction")
            or (kind in CLAIMS and not cited <= eligible)
        ):
            continue
        why = relation.explanation
        links.append(Candidate(a, b, kind, "agent", kind, relation.strength, why, cited))
    return links


async def ask_agent(tools: Tools, run: JobRun) -> AgentRun | None:  # type: ignore[type-arg]
    """The agent adds context. Its failure leaves the matching as it is."""
    async with run.read() as connection:
        observations = await repo.observations(connection, run.case_id)
        rules = await case_rules(connection, run.case_id)
    if len({item.account_id for item in observations if item.account_id}) < 2:
        return None
    agent = tools.team.intelligence
    request = IntelligenceRequest(
        schema_version="1", environment=environment(rules), observations=observations
    )
    try:
        return await run.call_agent(
            agent.name, agent.version, partial(agent.run, request, tools.model, rules)
        )
    except JobFailed:
        return None


async def correlate(tools: Tools, run: JobRun) -> None:
    answer = await ask_agent(tools, run)
    async with run.commit() as connection:
        found = await repo.eligible(connection, run.case_id)
        pairs = await repo.alike(connection, run.case_id, SIMILAR_TYPES, SIMILARITY, MAX_LINKS)
        links, limited = exact_and_similar(found, pairs)
        if answer:
            standing = {
                item.observation_id for item in await repo.observations(connection, run.case_id)
            }
            eligible = {item.observation_id for item in found}
            links += from_agent(answer.result.relations, eligible, standing)
        await store(connection, run.case_id, links, agent_answered=answer is not None)
        if limited:
            detail: dict[str, JsonValue] = {"count": limited}
            await audit.log(connection, run.case_id, "links.limited", "case", run.case_id, detail)
        if answer:
            await answer.record(connection)


async def store(
    connection: AsyncConnection,
    case_id: UUID,
    links: Sequence[Candidate],
    agent_answered: bool,
) -> None:
    """A link with the same findings keeps its version, and so what a person decided about it."""
    existing = {link.key: link for link in await repo.stored(connection, case_id)}
    wanted = {link.key: link for link in links}
    for key, link in wanted.items():
        old = existing.get(key)
        if old is None:
            link_id, revision = await repo.insert_link(connection, case_id, link), 1
        elif (
            old.status != "SUPERSEDED"
            and old.strength == link.strength
            and set(old.supports) == link.supports
        ):
            continue
        else:
            link_id, revision = old.link_id, old.revision + 1
            if old.status != "REJECTED":
                await repo.supersede(connection, old.link_id, old.revision)
        await repo.insert_version(connection, case_id, link_id, revision, link, RULE_VERSION)
        await announce(connection, case_id, link_id, revision, "PENDING")
    for key, old in existing.items():
        gone = key not in wanted and (agent_answered or old.basis_type != "agent")
        if gone and old.status not in ("SUPERSEDED", "REJECTED"):
            await repo.supersede(connection, old.link_id, old.revision)
            await announce(connection, case_id, old.link_id, old.revision, "SUPERSEDED")


async def announce(
    connection: AsyncConnection, case_id: UUID, link_id: UUID, revision: int, status: str
) -> None:
    payload: dict[str, JsonValue] = {
        "link_id": str(link_id),
        "revision": revision,
        "status": status,
    }
    await audit.emit(connection, case_id, "link.revised", payload)
