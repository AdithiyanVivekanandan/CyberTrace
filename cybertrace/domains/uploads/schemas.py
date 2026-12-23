from uuid import UUID

from cybertrace_contracts.base import Sha256
from pydantic import BaseModel


class Document(BaseModel):
    """An uploaded PDF. Its findings appear once the document extraction job has run.

    text_event_id is the event that findings point into. pages is null for a repeated upload.
    """

    event_id: UUID
    text_event_id: UUID
    pages: int | None
    sha256: Sha256
