"""Step 01 requires the quality gate to run for a fresh checkout in GitHub Actions."""

from pathlib import Path


def test_fresh_checkout_contains_the_ci_quality_gate() -> None:
    root = Path(__file__).resolve().parents[2]
    assert (root / ".github/workflows/check.yml").is_file()
