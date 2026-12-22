from typing import Literal

from pydantic import ValidationError
from pydantic_settings import BaseSettings, SettingsConfigDict

ENV_PREFIX = "CYBERTRACE_"


class SettingsError(Exception):
    """Settings are missing or invalid. The message names settings, never values."""


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix=ENV_PREFIX, env_ignore_empty=True, frozen=True, hide_input_in_errors=True
    )

    environment: Literal["dev", "demo"]
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"


def load_settings() -> Settings:
    """Read settings from environment variables. A blank value counts as missing."""
    try:
        # model_validate({}) still reads the environment, and type-checks without arguments.
        return Settings.model_validate({})
    except ValidationError as error:
        problems = [
            f"{ENV_PREFIX}{str(item['loc'][0]).upper()}: "
            + ("missing" if item["type"] == "missing" else "invalid value")
            for item in error.errors(include_input=False)
        ]
    raise SettingsError("Cannot start. " + "; ".join(problems))
