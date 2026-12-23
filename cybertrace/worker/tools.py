"""What the job steps work with."""

from dataclasses import dataclass

from cybertrace.agents.team import Team
from cybertrace.core.intake import IntakeClient
from cybertrace.evidence.reader import EvidenceReader
from cybertrace.gateway.client import Completer


@dataclass(frozen=True)
class Tools:
    reader: EvidenceReader
    team: Team
    model: Completer
    intake: IntakeClient | None = None  # Without it, pages are not fetched.
