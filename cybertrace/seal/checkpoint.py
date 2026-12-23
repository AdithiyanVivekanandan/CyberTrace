"""The head of the manifest chain, kept in a file away from the database.

A chain whose tail was cut off is consistent in itself. Only a copy of the head shows it.
"""

import fcntl
import json
import os
from dataclasses import asdict, dataclass
from pathlib import Path

NAME = "checkpoint.json"


@dataclass(frozen=True)
class Checkpoint:
    entry_seq: int
    entry_hash: str  # Hexadecimal.


def read(directory: Path) -> Checkpoint | None:
    """None if none was written yet. A damaged file is an error, never a reason to start over."""
    try:
        data = (directory / NAME).read_text(encoding="utf-8")
    except FileNotFoundError:
        return None
    return Checkpoint(**json.loads(data))


def move_forward(directory: Path, checkpoint: Checkpoint) -> None:
    """Writers take turns, also across processes, and an older head never replaces a newer one.

    Nothing is awaited under the lock, so one waiting writer cannot stop the one that holds it.
    """
    with (directory / f"{NAME}.lock").open("w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        current = read(directory)
        if current is None or checkpoint.entry_seq > current.entry_seq:
            write(directory, checkpoint)


def write(directory: Path, checkpoint: Checkpoint) -> None:
    """The file is the old one or the new one, never a part of either."""
    partial = directory / f"{NAME}.partial"
    with partial.open("w", encoding="utf-8") as file:
        json.dump(asdict(checkpoint), file)
        file.flush()
        os.fsync(file.fileno())
    partial.replace(directory / NAME)
    folder = os.open(directory, os.O_RDONLY)
    try:
        os.fsync(folder)
    finally:
        os.close(folder)
