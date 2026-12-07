"""Progress and cancellation for long-running requests.

Heavy requests (processing, PBR generation, folder import) run on worker
threads. Each gets a Job: the work calls ``job.progress(...)`` now and then
and ``job.check()`` between steps, which raises :class:`Cancelled` once the
extension sent ``job.cancel`` for that request.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Callable
from typing import Any


class Cancelled(Exception):
    """The user cancelled the request."""


class Job:
    MIN_INTERVAL_S = 0.2

    def __init__(self, job_id: Any = None, notify: Callable[[dict], None] | None = None):
        self.id = job_id
        self._notify = notify
        self._cancel = threading.Event()
        self._last = 0.0

    def cancel(self) -> None:
        self._cancel.set()

    @property
    def cancelled(self) -> bool:
        return self._cancel.is_set()

    def check(self) -> None:
        if self._cancel.is_set():
            raise Cancelled("Cancelled")

    def progress(self, fraction: float, message: str = "") -> None:
        """Reports progress (0..1); throttled so the extension is not flooded."""
        self.check()
        now = time.monotonic()
        if self._notify is None or (now - self._last < self.MIN_INTERVAL_S and fraction < 1):
            return
        self._last = now
        self._notify(
            {"id": self.id, "fraction": round(max(0.0, min(1.0, fraction)), 3), "message": message}
        )


NO_JOB = Job()
