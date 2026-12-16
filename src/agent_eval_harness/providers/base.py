"""Shared provider types and the live-call budget (CONVENTIONS 5.1, 5.2)."""

from __future__ import annotations

import json
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol


class ProviderError(RuntimeError):
    """The provider could not produce a usable answer."""


class BudgetExceeded(ProviderError):
    """The live-call cap of this repo is used up; no call was made."""


@dataclass(frozen=True)
class Completion:
    text: str
    is_error: bool
    cost_usd: float | None
    duration_ms: int | None
    usage: dict[str, Any] = field(default_factory=dict)
    raw: dict[str, Any] = field(default_factory=dict)
    model: str | None = None


class Provider(Protocol):
    name: str
    model: str

    def complete(self, prompt: str, system: str | None = None) -> Completion: ...


def parse_result(envelope: Any, requested_model: str | None = None) -> Completion:
    """Read the claude CLI `--output-format json` result envelope.

    `is_error` decides success: a captured auth failure has `subtype: "success"` and
    `is_error: true`. A success envelope names its model(s) as the keys of `modelUsage`; a failed
    call has an empty `modelUsage`, so the requested model is kept as the fallback.
    """
    if not isinstance(envelope, dict) or envelope.get("type") != "result":
        raise ValueError("not a claude CLI result envelope")
    text = envelope.get("result")
    if not isinstance(text, str) or not isinstance(envelope.get("is_error"), bool):
        raise ValueError("result envelope without result text or is_error flag")
    cost = envelope.get("total_cost_usd")
    duration = envelope.get("duration_ms")
    used = envelope.get("modelUsage")
    models = sorted(used) if isinstance(used, dict) else []
    return Completion(
        text=text,
        is_error=envelope["is_error"],
        cost_usd=float(cost)
        if isinstance(cost, int | float) and not isinstance(cost, bool)
        else None,
        duration_ms=int(duration) if isinstance(duration, int | float) else None,
        usage=dict(envelope.get("usage") or {}),
        raw=envelope,
        model=",".join(models) if models else requested_model,
    )


class CallBudget:
    """Counter file `calls.jsonl`; refuses call N+1 of a cap of N. Retries count too."""

    def __init__(self, path: Path, cap: int, clock: Callable[[], float] = time.time):
        self.path = Path(path)
        self.cap = cap
        self.clock = clock

    def used(self) -> int:
        if not self.path.is_file():
            return 0
        return sum(1 for line in self.path.read_text(encoding="utf-8").splitlines() if line.strip())

    def spend(self, kind: str, **info: Any) -> int:
        n = self.used()
        if n >= self.cap:
            raise BudgetExceeded(f"live-call cap {self.cap} reached ({self.path.name})")
        self.path.parent.mkdir(parents=True, exist_ok=True)
        entry = {"n": n + 1, "ts": round(self.clock(), 3), "kind": kind, **info}
        with self.path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(entry, sort_keys=True) + "\n")
        return n + 1

    def note(self, n: int, **info: Any) -> None:
        """Append the outcome of call n (does not count as a call)."""
        with self.path.with_name("calls-outcome.jsonl").open("a", encoding="utf-8") as fh:
            fh.write(json.dumps({"n": n, **info}, sort_keys=True) + "\n")
