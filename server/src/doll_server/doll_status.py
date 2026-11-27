"""Is the doll connected, when was it last heard, and how full is its battery? (shown in the parent app)

Held in memory only: it describes the present moment, so nothing needs to survive a restart.
Written by the WebSocket handler (one thread at a time per message) and read by the parent API.
"""

from __future__ import annotations

import threading
from datetime import UTC, datetime
from typing import Any


class DollStatus:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._connected = False
        self._last_seen: datetime | None = None
        self._battery: int | None = None

    def connect(self) -> None:
        with self._lock:
            self._connected = True
            self._last_seen = datetime.now(UTC)

    def disconnect(self) -> None:
        with self._lock:
            self._connected = False

    def touch(self) -> None:
        """Something was heard from the doll just now."""
        with self._lock:
            self._last_seen = datetime.now(UTC)

    def set_battery(self, percent: Any) -> bool:
        """Remember the battery level the doll reported. Anything that is not a whole number from 0 to 100 is ignored."""
        if isinstance(percent, bool) or not isinstance(percent, int) or not 0 <= percent <= 100:
            return False
        with self._lock:
            self._battery = percent
        return True

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            return {
                "online": self._connected,
                "last_seen": self._last_seen.isoformat(timespec="seconds") if self._last_seen else None,
                "battery_percent": self._battery,
            }
