from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, SecretStr


class LoginRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)

    email: Annotated[str, Field(pattern=r"^[^@\s\x00]+@[^@\s\x00]+$", max_length=254)]
    password: Annotated[SecretStr, Field(min_length=1, max_length=200)]


class Me(BaseModel):
    user_id: UUID
    tenant_id: UUID
    email: str
    display_name: str
    role: Literal["investigator", "supervisor", "admin"]
