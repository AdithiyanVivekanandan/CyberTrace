"""Telegram bots. Checked against https://core.telegram.org/bots/api on 2026-12-23."""

from collections.abc import Mapping
from datetime import UTC, datetime, timedelta
from typing import Annotated, Literal

import httpx
from pydantic import Field, SecretStr, ValidationError

from cybertrace.connectors.base import (
    AccountStatus,
    Challenge,
    Element,
    MalformedDeliveryError,
    ParsedEvent,
    PlatformError,
    PlatformPart,
    SendResult,
    Time,
    canonical,
    fetch,
    not_accepted,
    read_json,
    refusal,
    same,
)
from cybertrace.domains.connections.schemas import CapabilityState, Operation

SECRET_HEADER = "x-telegram-bot-api-secret-token"  # noqa: S105 - the name of a header
UPDATE_TYPES = ["message", "edited_message"]
Integer = Annotated[int, Field(strict=True)]


class Chat(PlatformPart):
    id: Integer
    type: str


class Message(PlatformPart):
    message_id: Integer
    date: Time
    edit_date: Time | None = None
    chat: Chat
    text: str | None = None
    caption: str | None = None


class Update(PlatformPart):
    update_id: Integer
    message: Message | None = None
    edited_message: Message | None = None


class Identified(PlatformPart):
    update_id: Integer


class UpdateBatch(PlatformPart):
    ok: Literal[True]
    result: list[object]


class Bot(PlatformPart):
    id: Integer
    username: str


class BotAnswer(PlatformPart):
    result: Bot


class SentMessage(PlatformPart):
    message_id: Integer


class SentAnswer(PlatformPart):
    result: SentMessage


class Parameters(PlatformPart):
    retry_after: Annotated[int, Field(ge=0, le=86_400)] | None = None


class Refused(PlatformPart):
    parameters: Parameters = Parameters()


class TelegramConnector:
    auth_method = "telegram_secret_token"
    decoder_version = "telegram-1"
    reply_window: timedelta | None = None

    def __init__(
        self,
        http: httpx.AsyncClient,
        api_url: str,
        token: SecretStr | None,
        webhook_secret: SecretStr | None,
    ) -> None:
        self.http = http
        self.api_url = api_url.rstrip("/")
        self.token = token
        self.webhook_secret = webhook_secret

    def verify(self, headers: Mapping[str, str], body: bytes) -> bool:
        if self.webhook_secret is None:
            return False
        return same(self.webhook_secret.get_secret_value(), headers.get(SECRET_HEADER, ""))

    def challenge(self, query: Mapping[str, str]) -> Challenge | None:
        """Telegram does not check the address with a request."""
        return None

    def parse(self, body: bytes) -> list[Element]:
        """A webhook delivers one update at a time."""
        update = read_json(body)
        if not isinstance(update, dict):
            raise MalformedDeliveryError
        return [parse_update("update", update)]

    async def get_updates(self, offset: str | None, wait_s: int) -> bytes:
        """The exact answer to one long poll. The offset confirms all updates before it."""
        parameters: dict[str, object] = {"timeout": wait_s, "allowed_updates": UPDATE_TYPES}
        if offset is not None:
            parameters["offset"] = int(offset)
        return await self.call("getUpdates", parameters, wait_s + 10)

    def parse_updates(self, body: bytes) -> tuple[list[Element], str | None]:
        """The elements of a poll, and the offset that confirms them."""
        try:
            batch = UpdateBatch.model_validate(read_json(body))
            ids = [Identified.model_validate(item).update_id for item in batch.result]
        except ValidationError as error:
            raise MalformedDeliveryError from error
        elements = [parse_update(f"result[{n}]", item) for n, item in enumerate(batch.result)]
        return elements, str(max(ids) + 1) if ids else None

    async def send(self, thread_ref: str, text: str, timeout_s: float) -> SendResult:
        """Only the dispatcher calls this. No answer, or a server error, means unknown."""
        message = {
            "chat_id": int(thread_ref),
            "text": text,
            "link_preview_options": {"is_disabled": True},
        }
        try:
            body = await self.call("sendMessage", message, timeout_s)
        except PlatformError as error:
            return not_accepted(error)
        try:
            sent = SentAnswer.model_validate_json(body).result
        except ValidationError:
            return SendResult("unknown", body, http_status=200, error_code="BAD_ANSWER")
        return SendResult("accepted", body, str(sent.message_id), 200)

    def capabilities(self) -> dict[Operation, CapabilityState]:
        """Bots get no read or delivery status and cannot read older messages."""
        return {
            "receive": "SUPPORTED",
            "send": "SUPPORTED",
            "edit_events": "SUPPORTED",
            "attachments": "UNVERIFIED",
            "history": "UNSUPPORTED",
            "delivery_status": "UNSUPPORTED",
            "read_status": "UNSUPPORTED",
        }

    async def status(self) -> AccountStatus:
        try:
            bot = BotAnswer.model_validate_json(await self.call("getMe", {}, 10)).result
        except PlatformError as error:
            return AccountStatus(working=False, error_code=error.code)
        except ValidationError:
            return AccountStatus(working=False, error_code="BAD_ANSWER")
        return AccountStatus(True, frozenset({str(bot.id), bot.username.lower()}))

    async def set_webhook(self, url: str) -> None:
        if self.webhook_secret is None:
            raise PlatformError("NO_WEBHOOK_SECRET")
        secret = self.webhook_secret.get_secret_value()
        settings = {"url": url, "secret_token": secret, "allowed_updates": UPDATE_TYPES}
        await self.call("setWebhook", settings, 10)

    async def call(self, method: str, parameters: Mapping[str, object], timeout_s: float) -> bytes:
        if self.token is None:
            raise PlatformError("NO_TOKEN")
        url = f"{self.api_url}/bot{self.token.get_secret_value()}/{method}"
        status, answer = await fetch(
            self.http, "POST", url, json_body=parameters, timeout_s=timeout_s
        )
        if status != 200:
            raise refusal(status, answer, retry_after(answer) if status == 429 else None)
        return answer


def retry_after(body: bytes) -> int | None:
    try:
        return Refused.model_validate_json(body).parameters.retry_after
    except ValidationError:
        return None


def parse_update(path: str, item: object) -> Element:
    """Only private chats can belong to a case. A group holds people who did not consent."""
    body = canonical(item)
    try:
        update = Update.model_validate(item)
        message = update.message or update.edited_message
        if message is None or message.chat.type != "private":
            return Element(path, body, None, "unrouted_thread")
        edited = update.message is None
        time = (message.edit_date if edited else None) or message.date
        event = ParsedEvent(
            kind="message_edited" if edited else "message_received",
            provider_event_id=str(update.update_id),
            thread_ref=str(message.chat.id),
            message_ref=str(message.message_id),
            text=message.text if message.text is not None else message.caption,
            provider_time=datetime.fromtimestamp(time, UTC),
        )
    except ValidationError:
        return Element(path, body, None)
    return Element(path, body, event)
