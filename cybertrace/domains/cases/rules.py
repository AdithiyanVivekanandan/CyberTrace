"""What a case allows, as an agent run must see it. Read from the database, never from an agent."""

from uuid import UUID

from cybertrace_contracts.names import Environment
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

from cybertrace.gateway.schemas import CaseRules


async def case_rules(connection: AsyncConnection, case_id: UUID) -> CaseRules:
    result = await connection.execute(
        text(
            "SELECT c.workspace, n.external_ai_allowed FROM control.cases c"
            " JOIN control.tenants n ON n.tenant_id = c.tenant_id WHERE c.case_id = :case_id"
        ),
        {"case_id": case_id},
    )
    return CaseRules.model_validate(dict(result.mappings().one()))


def environment(rules: CaseRules) -> Environment:
    return "simulated" if rules.workspace == "simulation" else "authorized_test"
