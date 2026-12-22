import asyncio

import httpx

from cybertrace.api.app import create_app
from cybertrace.core.config import ApiSettings, DatabaseSettings


def test_refused_preflight_uses_error_envelope_and_request_id() -> None:
    db = DatabaseSettings.model_validate(
        {"case_api_password": "fixture", "evidence_api_password": "fixture"}
    )
    app = create_app(ApiSettings(allowed_origins=["https://ui.example"]), db)

    async def preflight() -> httpx.Response:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="https://api.example"
        ) as client:
            return await client.options(
                "/v1/me",
                headers={"Origin": "https://other.example", "Access-Control-Request-Method": "GET"},
            )

    response = asyncio.run(preflight())
    assert 400 <= response.status_code < 500
    assert "x-request-id" in response.headers
    assert response.json()["error"]["code"]
