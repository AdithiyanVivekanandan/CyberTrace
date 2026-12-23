from ipaddress import ip_address
from pathlib import Path
from typing import Annotated, Literal, Self
from urllib.parse import urlsplit

from pydantic import AfterValidator, BeforeValidator, Field, SecretStr, ValidationError
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

ENV_PREFIX = "CYBERTRACE_"


class SettingsError(Exception):
    """Settings are missing or invalid. The message names settings, never values."""


class EnvironmentSettings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix=ENV_PREFIX, env_ignore_empty=True, frozen=True, hide_input_in_errors=True
    )

    @classmethod
    def load(cls) -> Self:
        """Read settings from environment variables. A blank value counts as missing."""
        try:
            # model_validate({}) still reads the environment, and type-checks without arguments.
            return cls.model_validate({})
        except ValidationError as error:
            problems = [
                f"{setting_name(str(item['loc'][0]))}: "
                + ("missing" if item["type"] == "missing" else "invalid value")
                for item in error.errors(include_input=False)
            ]
        raise SettingsError("Cannot start. " + "; ".join(problems))


def setting_name(field: str) -> str:
    """Environment variable of a field. Upper-case names are the variables Compose also reads."""
    return field if field.isupper() else f"{ENV_PREFIX}{field.upper()}"


class Settings(EnvironmentSettings):
    environment: Literal["dev", "demo"]
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"


def split_list(value: object) -> object:
    return [item.strip() for item in value.split(",")] if isinstance(value, str) else value


Origin = Annotated[str, Field(pattern=r"^https?://[^/\s*,]+$")]
HttpUrl = Annotated[str, Field(pattern=r"^https?://[^\s?#@]+$")]


class IntakeAccess(EnvironmentSettings):
    """Where intake is, and the secret that opens it. Without the secret, nothing uses it."""

    intake_url: HttpUrl = "http://127.0.0.1:8004"
    intake_secret: SecretStr | None = None


class IntakeSettings(IntakeAccess):
    """Intake listens only where the API and the worker can reach it, never in public."""

    intake_host: str = "127.0.0.1"
    intake_port: int = Field(default=8004, ge=0, le=65535)


class ApiSettings(IntakeAccess):
    """Browsers may only call the API from the allowed origins, written like https://ui.example."""

    allowed_origins: Annotated[list[Origin], NoDecode, BeforeValidator(split_list)]
    api_host: str = "127.0.0.1"
    api_port: int = Field(default=8000, ge=0, le=65535)


def is_local_host(host: str) -> bool:
    """This machine, a private network, or a container name."""
    try:
        return ip_address(host).is_private
    except ValueError:
        return bool(host) and "." not in host


def local_url(value: str) -> str:
    if not is_local_host(urlsplit(value).hostname or ""):
        raise ValueError("the local model must be on this machine or a private network")
    return value


class BrowserAccess(EnvironmentSettings):
    """Where the browser process is, and the secret that opens it."""

    browser_url: HttpUrl = "http://127.0.0.1:8005"
    browser_secret: SecretStr | None = None


class BrowserSettings(BrowserAccess):
    """The browser process has no database. It reaches the model gateway and the visited sites."""

    browser_host: str = "127.0.0.1"
    browser_port: int = Field(default=8005, ge=0, le=65535)
    gateway_url: Annotated[HttpUrl, AfterValidator(local_url)] = "http://127.0.0.1:8002"
    chromium_path: str | None = None  # Blank means the browser that Playwright installed.
    browser_headed: bool = False  # A visible window, to watch a visit.
    agents: dict[str, str] = Field(default_factory=dict)


class GatewaySettings(EnvironmentSettings):
    """The model server speaks the OpenAI protocol: Ollama, vLLM and others.

    The external model is used only if its address and name are both set, and the case allows it.
    """

    model_url: Annotated[HttpUrl, AfterValidator(local_url)] = "http://127.0.0.1:11434/v1"
    model_name: str = "qwen3.5:4b"
    model_api_key: SecretStr | None = None
    model_calls_in_flight: int = Field(default=2, ge=1, le=64)
    model_queue_size: int = Field(default=50, ge=1, le=1_000)
    external_model_url: HttpUrl | None = None
    external_model_name: str | None = None
    external_model_api_key: SecretStr | None = None
    gateway_host: str = "127.0.0.1"
    gateway_port: int = Field(default=8002, ge=0, le=65535)


class CaptureSettings(EnvironmentSettings):
    """secrets_dir holds one file per provider secret, as Docker secrets do."""

    capture_host: str = "127.0.0.1"
    capture_port: int = Field(default=8003, ge=0, le=65535)
    secrets_dir: Path = Path("/run/secrets")
    telegram_api_url: HttpUrl = "https://api.telegram.org"
    graph_api_url: HttpUrl = "https://graph.facebook.com"
    instagram_api_url: HttpUrl = "https://graph.instagram.com"
    x_api_url: HttpUrl = "https://api.x.com"


class DispatcherSettings(CaptureSettings, BrowserAccess):
    """The dispatcher sends to the platforms, and to websites through the browser process."""


class WorkerSettings(IntakeAccess):
    gateway_url: Annotated[HttpUrl, AfterValidator(local_url)] = "http://127.0.0.1:8002"
    worker_lease_seconds: int = Field(default=120, ge=2, le=3_600)
    # Agent name to "module:function", as JSON. Agents that are not named keep their stand-ins.
    agents: dict[str, str] = Field(default_factory=dict)


class SealSettings(EnvironmentSettings):
    """The checkpoint folder should be on another disk than the database."""

    checkpoint_dir: Path


class DatabaseSettings(EnvironmentSettings):
    """Where the databases are, and passwords. Each process is given only its own passwords."""

    evidence_db_host: str = "127.0.0.1"
    evidence_db_port: int | None = None
    case_db_host: str = "127.0.0.1"
    case_db_port: int | None = None
    postgres_port: int = Field(default=5432, validation_alias="POSTGRES_PORT")

    postgres_password: SecretStr | None = Field(default=None, validation_alias="POSTGRES_PASSWORD")
    evidence_api_password: SecretStr | None = None
    evidence_capture_password: SecretStr | None = None
    evidence_relay_password: SecretStr | None = None
    evidence_worker_password: SecretStr | None = None
    evidence_dispatcher_password: SecretStr | None = None
    evidence_seal_password: SecretStr | None = None
    case_api_password: SecretStr | None = None
    case_capture_password: SecretStr | None = None
    case_relay_password: SecretStr | None = None
    case_worker_password: SecretStr | None = None
    case_dispatcher_password: SecretStr | None = None
    case_reconciler_password: SecretStr | None = None

    def address(self, database: str) -> tuple[str, int]:
        if database == "evidence_db":
            return self.evidence_db_host, self.evidence_db_port or self.postgres_port
        return self.case_db_host, self.case_db_port or self.postgres_port

    def passwords(self, fields: list[str]) -> dict[str, str]:
        """Return the named passwords, or fail naming every missing one."""
        secrets: dict[str, SecretStr | None] = {name: getattr(self, name) for name in fields}
        missing = [name for name, secret in secrets.items() if secret is None]
        if missing:
            names = "; ".join(f"{self.variable(name)}: missing" for name in missing)
            raise SettingsError(f"Cannot start. {names}")
        return {name: secret.get_secret_value() for name, secret in secrets.items() if secret}

    @staticmethod
    def variable(field: str) -> str:
        return "POSTGRES_PASSWORD" if field == "postgres_password" else setting_name(field)
