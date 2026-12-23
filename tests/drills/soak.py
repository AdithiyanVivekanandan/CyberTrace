"""Steady load at demo scale, then a check for loss, duplicates, stuck jobs, connections and memory.

Run: make soak (two hours), or make soak MINUTES=10.
"""

import argparse
import time
from itertools import cycle
from pathlib import Path

from tests.drills.failures import deliver, settle
from tests.drills.stack import Stack, investigator, say, stack

CONVERSATIONS = 5
EVERY_S = 3.0  # Twenty messages a minute, which is more than five people type.
SAMPLE_S = 300
CONNECTIONS = "SELECT count(*) FROM pg_stat_activity WHERE datname IN ('case_db', 'evidence_db')"
ALLOWED_GROWTH = 1.3  # After the first sample, when pools and caches are warm.


def memory_mb(running: Stack) -> dict[str, int]:
    """Resident memory of each process, from the kernel. Linux only."""
    found = {}
    for name, process in running.running.items():
        status = Path(f"/proc/{process.pid}/status").read_text()
        kilobytes = next(line.split()[1] for line in status.splitlines() if "VmRSS" in line)
        found[name] = int(kilobytes) // 1024
    return found


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--minutes", type=float, default=120)
    minutes = parser.parse_args().minutes
    with stack() as running, investigator(running) as me:
        case = me.case()
        chats = [me.chat(case, str(1000 + number)) for number in range(CONVERSATIONS)]
        samples: list[tuple[dict[str, int], int]] = []
        started = time.monotonic()
        sample_every = min(SAMPLE_S, minutes * 60 / 5)
        next_sample = started + sample_every
        sent = 0
        for chat in cycle(chats):
            if time.monotonic() - started >= minutes * 60:
                break
            sent += 1
            deliver(me, chat, sent)
            if sent % 7 == 0:
                deliver(me, chat, sent)  # A redelivery.
            if time.monotonic() >= next_sample:
                next_sample += sample_every
                samples.append((memory_mb(running), running.count(CONNECTIONS)))
                running.check_alive()
                used, connections = samples[-1]
                say(f"{sent} messages, {sum(used.values())} MB, {connections} connections")
            time.sleep(EVERY_S)
        settle(me, sent)
        samples.append((memory_mb(running), running.count(CONNECTIONS)))
        (first, connections_first), (last, connections_last) = samples[0], samples[-1]
        for name, mb in last.items():
            say(f"memory {name}: {first[name]} -> {mb} MB")
        grown = [n for n, mb in last.items() if mb > first[n] * ALLOWED_GROWTH + 10]
        say(f"connections: {connections_first} -> {connections_last}")
        assert not grown, f"memory grew: {grown}"
        assert connections_last <= connections_first + 5, "connections grew"
    say(f"PASS  soak: {minutes:g} minutes, {sent} messages, none lost or doubled, nothing stuck")


if __name__ == "__main__":
    main()
