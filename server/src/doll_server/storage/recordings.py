"""The child's voice for each alert: one WAV file per alert, named after the alert's id.

Only the recording of a sentence that raised an alert is kept, never ordinary talk. A recording lives exactly as long as
its alert: deleted with it (by the parent, or after 30 days). Files are on the PC only (server/data/alert_audio/, never
committed) and are served only to a paired phone.
"""

from __future__ import annotations

import logging
import re
from pathlib import Path

from ..core.audio import pcm16_to_wav

log = logging.getLogger("doll_server.recordings")

_NAME = re.compile(r"^(\d+)\.wav$")


class AlertRecordings:
    def __init__(self, folder: Path) -> None:
        self._folder = Path(folder)
        self._folder.mkdir(parents=True, exist_ok=True)

    def _path(self, alert_id: int) -> Path:
        return self._folder / f"{int(alert_id)}.wav"

    def save(self, alert_id: int, pcm16: bytes, sample_rate: int) -> None:
        try:
            self._path(alert_id).write_bytes(pcm16_to_wav(pcm16, sample_rate))
        except OSError:  # a full disk must not stop the doll: the alert and its sentence are already saved
            log.exception("could not save the recording of alert %s", alert_id)

    def load(self, alert_id: int) -> bytes | None:
        path = self._path(alert_id)
        return path.read_bytes() if path.is_file() else None

    def has(self, alert_id: int) -> bool:
        return self._path(alert_id).is_file()

    def delete(self, alert_id: int) -> None:
        self._path(alert_id).unlink(missing_ok=True)

    def keep_only(self, alert_ids: set[int]) -> None:
        """Delete every recording whose alert no longer exists (deleted, or older than 30 days)."""
        for path in self._folder.iterdir():
            match = _NAME.match(path.name)
            if match and int(match.group(1)) not in alert_ids:
                path.unlink(missing_ok=True)
