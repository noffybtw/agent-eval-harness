"""What every target returns, and the shared timing helper."""

from __future__ import annotations

import re
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Protocol

from ..providers import Completion, Provider


@dataclass(frozen=True)
class TargetResult:
    text: str
    error: str | None
    wall_ms: int
    completion: Completion | None = None
    stop: bool = False  # the live-call budget is used up: the runner stops here

    @property
    def latency_ms(self) -> int:
        """Provider-reported duration when the target returns one, else wall time."""
        if self.completion is not None and self.completion.duration_ms is not None:
            return self.completion.duration_ms
        return self.wall_ms


_HOST_PATH = re.compile(r"(?:/home|/Users|/root|/tmp|/var/folders|/private)(?:/[^\s'\":]*)?")


def redact_paths(text: str) -> str:
    """Replace absolute home and temp paths before an error text is written to a row."""
    return _HOST_PATH.sub("<path>", text)


class Target(Protocol):
    kind: str

    def run(
        self, text: str, provider_factory: Callable[[], Provider], timeout_s: float
    ) -> TargetResult: ...


class Stopwatch:
    def __init__(self, clock: Callable[[], float] = time.perf_counter):
        self.clock = clock
        self.start = clock()

    def ms(self) -> int:
        return int((self.clock() - self.start) * 1000)
