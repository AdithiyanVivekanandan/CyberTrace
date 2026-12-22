import subprocess
import sys

import pytest

from cybertrace.core.config import SettingsError, load_settings

PLANTED = "planted-value-that-must-not-appear"


@pytest.fixture(autouse=True)
def _clean_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("CYBERTRACE_ENVIRONMENT", raising=False)
    monkeypatch.delenv("CYBERTRACE_LOG_LEVEL", raising=False)


def test_settings_come_from_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CYBERTRACE_ENVIRONMENT", "demo")
    monkeypatch.setenv("CYBERTRACE_LOG_LEVEL", "WARNING")
    settings = load_settings()
    assert (settings.environment, settings.log_level) == ("demo", "WARNING")


def test_log_level_defaults_to_info(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CYBERTRACE_ENVIRONMENT", "dev")
    assert load_settings().log_level == "INFO"


def test_blank_required_setting_counts_as_missing(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CYBERTRACE_ENVIRONMENT", "")
    with pytest.raises(SettingsError, match="CYBERTRACE_ENVIRONMENT: missing"):
        load_settings()


def test_missing_setting_stops_startup_without_printing_values() -> None:
    result = subprocess.run(
        [sys.executable, "-c", "from cybertrace.core.config import load_settings; load_settings()"],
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
