"""Writes openapi.json. Run: make openapi"""

import json
from pathlib import Path

from cybertrace.api.app import create_app
from cybertrace.core.config import ApiSettings, DatabaseSettings

FILE = Path(__file__).parents[2] / "openapi.json"


def openapi_text() -> str:
    """The app connects to nothing until it serves a request, so these values are never used."""
    unused = {"case_api_password": "unused", "evidence_api_password": "unused"}
    app = create_app(ApiSettings(allowed_origins=[]), DatabaseSettings.model_validate(unused))
    return json.dumps(app.openapi(), ensure_ascii=False, indent=2) + "\n"


if __name__ == "__main__":
    FILE.write_text(openapi_text(), encoding="utf-8")
