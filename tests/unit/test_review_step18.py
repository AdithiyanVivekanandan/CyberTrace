"""A relation that lost a cited observation must be revalidated before storage."""

from uuid import uuid4

from cybertrace_contracts.agents import Relation

from cybertrace.domains.intelligence.correlate import from_agent


def test_agent_link_is_withheld_when_one_accounts_citation_is_gone() -> None:
    first, second, first_citation, second_citation = (uuid4() for _ in range(4))
    relation = Relation(
        account_a=first,
        account_b=second,
        relation_type="shared_contact_claim",
        strength="exact",
        observation_ids=[first_citation, second_citation],
        explanation="The two accounts gave the same contact.",
    )
    assert from_agent([relation], eligible={first_citation}, standing={first_citation}) == []
