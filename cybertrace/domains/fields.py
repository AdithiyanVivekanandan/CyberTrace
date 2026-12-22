"""Field types shared by the API's request models."""

from typing import Annotated

from pydantic import BaseModel, ConfigDict, StringConstraints

Line = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=200, pattern=r"^[^\r\n\t]*$"),
]
LongText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=5_000)]


class Command(BaseModel):
    """The body of a request that changes something."""

    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)
