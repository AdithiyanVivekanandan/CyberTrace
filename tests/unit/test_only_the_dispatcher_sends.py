"""The safety rule "only the dispatcher sends anything outside", checked in the source."""

import ast
from pathlib import Path

SOURCE = Path(__file__).parents[2] / "cybertrace"


def test_no_other_module_calls_send() -> None:
    callers = {
        path.relative_to(SOURCE).parts[0]
        for path in SOURCE.rglob("*.py")
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8")))
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == "send"
    }
    assert callers == {"dispatcher"}
