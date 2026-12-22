"""Runs the mock API without a database.

python -m cybertrace.mock --origin http://localhost:5173 --port 8001
"""

import argparse

import uvicorn

from cybertrace.mock.server import create_mock


def main() -> None:
    parser = argparse.ArgumentParser(prog="python -m cybertrace.mock")
    parser.add_argument("--origin", action="append", help="address of the dashboard; may repeat")
    parser.add_argument("--port", type=int, default=8001)
    options = parser.parse_args()
    origins = options.origin or ["http://localhost:5173", "http://localhost:3000"]
    uvicorn.run(create_mock(origins), host="127.0.0.1", port=options.port)


if __name__ == "__main__":
    main()
