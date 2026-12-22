from typing import Protocol
from uuid import UUID, uuid4


class IdGenerator(Protocol):
    def new_id(self) -> UUID:
        """Return an ID that has not been used before."""


class RandomIds:
    def new_id(self) -> UUID:
        return uuid4()
