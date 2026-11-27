"""Pairing a parent's phone with the server using a short one-time code.

The parent asks for a code (printed in the server log at start-up, or from an already paired phone), types it in the new phone's
app, and the phone gets its own long secret token. The code lives 10 minutes, works once and is cancelled after 5 wrong tries, so
guessing one million possibilities is not possible. Each phone has its own token that can be removed ("revoked") without changing
the others. Only a hash of a token is stored.
"""

from __future__ import annotations

import hashlib
import secrets
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass

from ..storage.db import Database

CODE_LIFETIME_S = 600
MAX_WRONG_TRIES = 5


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


@dataclass
class _Code:
    value: str
    expires: float
    wrong: int = 0


class Pairing:
    def __init__(self, db: Database, clock: Callable[[], float] = time.monotonic) -> None:
        self._db = db
        self._clock = clock
        self._lock = threading.Lock()
        self._code: _Code | None = None

    def new_code(self) -> str:
        """A fresh 6-digit code. It replaces any earlier one."""
        with self._lock:
            self._code = _Code(f"{secrets.randbelow(1_000_000):06d}", self._clock() + CODE_LIFETIME_S)
            return self._code.value

    def redeem(self, code: str, name: str) -> tuple[int, str] | None:
        """(device id, token) when the code is right, else None. A right code is used up; too many wrong ones cancel it."""
        with self._lock:
            current = self._code
            if current is None or self._clock() > current.expires:
                self._code = None
                return None
            if not secrets.compare_digest(code.strip(), current.value):
                current.wrong += 1
                if current.wrong >= MAX_WRONG_TRIES:
                    self._code = None
                return None
            self._code = None
        token = secrets.token_urlsafe(32)
        return self._db.add_device(name.strip()[:40] or "phone", hash_token(token)), token

    def is_valid(self, token: str) -> bool:
        """True for the token of a paired phone that was not removed."""
        return self._db.touch_device(hash_token(token))

    def devices(self) -> list[dict]:
        return self._db.devices()

    def revoke(self, device_id: int) -> bool:
        return self._db.revoke_device(device_id)
