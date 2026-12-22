"""Check a file against a contract: cybertrace-contracts check extraction my_output.json"""

import argparse
import sys
from pathlib import Path

from pydantic import ValidationError

from cybertrace_contracts.registry import CONTRACTS, schema_path, schema_text


def problems(name: str, text: str) -> list[str]:
    """Return what is wrong with a JSON text, without repeating its contents."""
    try:
        CONTRACTS[name].model_validate_json(text)
    except ValidationError as error:
        return [
            f"{'.'.join(map(str, item['loc'])) or name}: {item['msg']}"
            for item in error.errors(include_input=False, include_context=False, include_url=False)
        ]
    return []


def check(name: str, file: Path) -> int:
    try:
        found = problems(name, file.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError) as error:
        found = [f"cannot read the file: {type(error).__name__}"]
    sys.stdout.write("\n".join(found) + "\n" if found else f"valid {name}\n")
    return 1 if found else 0


def write_schemas() -> int:
    for name in CONTRACTS:
        schema_path(name).write_text(schema_text(name), encoding="utf-8")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(prog="cybertrace-contracts")
    commands = parser.add_subparsers(dest="command", required=True)
    checking = commands.add_parser("check", help="check a JSON file against a contract")
    checking.add_argument("contract", choices=CONTRACTS)
    checking.add_argument("file", type=Path)
    commands.add_parser("schemas", help="write the JSON Schema files again")
    options = parser.parse_args()
    if options.command == "check":
        return check(options.contract, options.file)
    return write_schemas()


if __name__ == "__main__":
    sys.exit(main())
