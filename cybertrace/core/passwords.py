"""Argon2id password hashes."""

import asyncio
import secrets
from concurrent.futures import ThreadPoolExecutor

from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError

HASHER = PasswordHasher()
# One check needs 64 MiB, so only a few run at a time. The rest wait.
THREADS = ThreadPoolExecutor(max_workers=4, thread_name_prefix="password")
UNKNOWN_USER_HASH = HASHER.hash(secrets.token_urlsafe())


def hash_password(password: str) -> str:
    return HASHER.hash(password)


def verify(stored_hash: str, password: str) -> bool:
    try:
        return HASHER.verify(stored_hash, password)
    except VerifyMismatchError:
        return False


async def password_matches(stored_hash: str | None, password: str) -> bool:
    """Check without blocking other requests. An unknown user takes as long as a known one."""
    loop = asyncio.get_running_loop()
    return await loop.run_in_executor(THREADS, verify, stored_hash or UNKNOWN_USER_HASH, password)
