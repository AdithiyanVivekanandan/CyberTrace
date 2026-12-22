"""Telegram bots. Checked against https://core.telegram.org/bots/api on 2026-12-23."""

import hmac
from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Annotated, Literal

import httpx
from pydantic import BaseModel, ConfigDict, Field, SecretStr, ValidationError

from cybertrace.connectors.base import (
    AccountStatus,
    Element,
    MalformedDeliveryError,
    ParsedEvent,
    SendResult,
    canonical,
    read_json,
)
from cybertrace.domains.connections.schemas import CapabilityState, Operation

SECRET_HEADER = "x-telegram-bot-api-secret-token"  # noqa: S105 - the name of a header
UPDATE_TYPES = ["message", "edited_message"]
MAX_RESPONSE_BYTES = 20_000_000
Integer = Annotated[int, Field(strict=True)]
Time = Annotated[int, Field(strict=True, ge=0, le=253_402_300_799)]  # Up to the year 9999.


class TelegramPart(BaseModel):
    """Telegram adds fields over time, so unknown ones are ignored."""

    model_config = ConfigDict(extra="ignore", hide_input_in_errors=True)


class Chat(TelegramPart):
    id: Integer
    type: str


class Message(TelegramPart):
    message_id: Integer
    date: Time
    edit_date: Time | None = None
    chat: Chat
    text: str | None = None
    caption: str | None = None


class Update(TelegramPart):
    update_id: Integer
    message: Message | None = None
    edited_message: Message | None = None


class Identified(TelegramPart):
    update_id: Integer


class UpdateBatch(TelegramPart):
    ok: Literal[True]
    result: list[object]


class Bot(TelegramPart):
    id: Integer
    username: str


class BotAnswer(TelegramPart):
    result: Bot


class SentMessage(TelegramPart):
    message_id: Integer


class SentAnswer(TelegramPart):
    result: SentMessage


class Parameters(TelegramPart):
    retry_after: Annotated[int, Field(ge=0, le=86_400)] | None = None


class Refused(TelegramPart):
    parameters: Parameters = Parameters()


class TelegramError(Exception):
    """A call that failed. The message never holds the address, because that contains the token."""

    def __init__(
        self, code: str, status: int | None = None, retry_after_s: int | None = None
    ) -> None:
        super().__init__(code)
        self.code = code
        self.status = status
        self.retry_after_s = retry_after_s


class TelegramConnector:
    auth_method = "telegram_secret_token"
    decoder_version = "telegram-1"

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
        expected = self.webhook_secret.get_secret_value().encode()
        return hmac.compare_digest(expected, headers.get(SECRET_HEADER, "").encode())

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
        except TelegramError as error:
            refused = error.code in ("NOT_REACHED", "NO_TOKEN", "REFUSED", "RATE_LIMITED")
            return SendResult(
                "failed" if refused else "unknown",
                b"",
                http_status=error.status,
                error_code=error.code,
                retry_after_s=error.retry_after_s,
            )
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
        except TelegramError as error:
            return AccountStatus(working=False, error_code=error.code)
        except ValidationError:
            return AccountStatus(working=False, error_code="BAD_ANSWER")
        return AccountStatus(True, frozenset({str(bot.id), bot.username.lower()}))

    async def set_webhook(self, url: str) -> None:
        if self.webhook_secret is None:
            raise TelegramError("NO_WEBHOOK_SECRET")
        secret = self.webhook_secret.get_secret_value()
        settings = {"url": url, "secret_token": secret, "allowed_updates": UPDATE_TYPES}
        await self.call("setWebhook", settings, 10)

    async def call(self, method: str, parameters: Mapping[str, object], timeout_s: float) -> bytes:
        if self.token is None:
            raise TelegramError("NO_TOKEN")
        url = f"{self.api_url}/bot{self.token.get_secret_value()}/{method}"
        answer = bytearray()
        try:
            async with self.http.stream(
                "POST", url, json=parameters, timeout=timeout_s
            ) as response:
                async for chunk in response.aiter_bytes():
                    answer += chunk
                    if len(answer) > MAX_RESPONSE_BYTES:
                        raise TelegramError("BAD_ANSWER", response.status_code)
        except (httpx.ConnectError, httpx.ConnectTimeout, httpx.PoolTimeout):
            raise TelegramError("NOT_REACHED") from None  # Nothing was sent.
        except httpx.HTTPError:
            raise TelegramError("NO_ANSWER") from None
        if response.status_code != 200:
            raise refusal(response.status_code, bytes(answer))
        return bytes(answer)


def refusal(status: int, body: bytes) -> TelegramError:
    if status >= 500 or status < 400:
        return TelegramError("SERVER_ERROR", status)
    if status != 429:
        return TelegramError("REFUSED", status)
    try:
        wait = Refused.model_validate_json(body).parameters.retry_after
    except ValidationError:
        wait = None
    return TelegramError("RATE_LIMITED", status, wait)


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
