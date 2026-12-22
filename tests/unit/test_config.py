import subprocess
import sys

import pytest

from cybertrace.core.config import DatabaseSettings, Settings, SettingsError

PLANTED = "planted-value-that-must-not-appear"


@pytest.fixture(autouse=True)
def _clean_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("CYBERTRACE_ENVIRONMENT", raising=False)
    monkeypatch.delenv("CYBERTRACE_LOG_LEVEL", raising=False)


def test_settings_come_from_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CYBERTRACE_ENVIRONMENT", "demo")
    monkeypatch.setenv("CYBERTRACE_LOG_LEVEL", "WARNING")
    settings = Settings.load()
    assert (settings.environment, settings.log_level) == ("demo", "WARNING")


def test_log_level_defaults_to_info(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CYBERTRACE_ENVIRONMENT", "dev")
    assert Settings.load().log_level == "INFO"


def test_blank_required_setting_counts_as_missing(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CYBERTRACE_ENVIRONMENT", "")
    with pytest.raises(SettingsError, match="CYBERTRACE_ENVIRONMENT: missing"):
        Settings.load()


def test_missing_setting_stops_startup_without_printing_values() -> None:
    result = subprocess.run(
        [sys.executable, "-c", "from cybertrace.core.config import Settings; Settings.load()"],
        env={"CYBERTRACE_LOG_LEVEL": PLANTED, "CYBERTRACE_OTHER_SECRET": PLANTED},
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    output = result.stdout + result.stderr
    assert result.returncode != 0
    assert "CYBERTRACE_ENVIRONMENT: missing" in output
    assert "CYBERTRACE_LOG_LEVEL: invalid" in output
    assert PLANTED not in output


def test_missing_passwords_are_all_named(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("POSTGRES_PASSWORD", raising=False)
    monkeypatch.setenv("CYBERTRACE_CASE_API_PASSWORD", PLANTED)
    monkeypatch.setenv("CYBERTRACE_EVIDENCE_API_PASSWORD", "")
    settings = DatabaseSettings.load()
    with pytest.raises(SettingsError) as caught:
        settings.passwords(["postgres_password", "case_api_password", "evidence_api_password"])
    assert "POSTGRES_PASSWORD: missing" in str(caught.value)
    assert "CYBERTRACE_EVIDENCE_API_PASSWORD: missing" in str(caught.value)
    assert "CASE_API" not in str(caught.value)
    assert PLANTED not in str(caught.value) + repr(settings)


def test_databases_share_the_compose_port_unless_told_otherwise(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("POSTGRES_PORT", "55432")
    monkeypatch.setenv("CYBERTRACE_CASE_DB_PORT", "6000")
    settings = DatabaseSettings.load()
    assert settings.address("evidence_db") == ("127.0.0.1", 55432)
    assert settings.address("case_db") == ("127.0.0.1", 6000)
