"""Instagram messaging with Instagram Login. See docs/connectors/instagram.md.

Its webhook has the same shape as Messenger's.
"""

from cybertrace.connectors.messenger import MessengerConnector
from cybertrace.domains.connections.schemas import CapabilityState, Operation


class InstagramConnector(MessengerConnector):
    """The account reference is the Instagram account ID. A thread is the sender's scoped ID."""

    decoder_version = "instagram-1"
    object_name = "instagram"
    max_text = 1_000  # Bytes, not characters.

    def length(self, text: str) -> int:
        return len(text.encode())

    def payload(self, thread_ref: str, text: str) -> dict[str, object]:
        return {"recipient": {"id": thread_ref}, "message": {"text": text}}

    def capabilities(self) -> dict[Operation, CapabilityState]:
        """Serving accounts that we do not own needs Meta's approval."""
        return super().capabilities() | {"edit_events": "UNVERIFIED"}
