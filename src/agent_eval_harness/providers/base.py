"""Shared provider types and the live-call budget (CONVENTIONS 5.1, 5.2)."""

from __future__ import annotations

import copy
import fcntl
import html
import json
import re
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol


class ProviderError(RuntimeError):
    """The provider could not produce a usable answer."""


class StopRun(ProviderError):
    """Every further call would fail or pass the cap: the command stops with exit 1, the cases
    not run stay missing (never an `error` row), and a rerun continues them."""

    def __init__(self, message: str, completion: Completion | None = None):
        super().__init__(message)
        self.completion = completion  # the error envelope that caused the stop, if any


class BudgetExceeded(StopRun):
    """The live-call cap of this repo is used up; no call was made."""


class ProviderDown(StopRun):
    """The provider cannot work: error envelope, binary missing, or provider errors in a row."""


# Fixed values for the per-call ids of a CLI envelope; nothing in the harness needs the real ones.
PLACEHOLDERS = {
    "session_id": "aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeee1",
    "uuid": "aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeee2",
}


# An e-mail address in any stored text (the CLI passes the account's login e-mail to the model, and
# an answer can quote it) becomes this placeholder, which is not an e-mail shape itself.
EMAIL = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9\-]+(?:\.[A-Za-z0-9\-]+)*\.[A-Za-z]{2,}")
EMAIL_PLACEHOLDER = "<email>"
# The same in JSON source text: an escape (\n, \u00e9) is skipped whole, so its last letter never
# starts an address; the result decodes to what `scrub` gives on the decoded value.
_EMAIL_IN_SOURCE = re.compile(r"\\u[0-9A-Fa-f]{4}|\\.|(" + EMAIL.pattern + ")")


def mask_emails(text: str) -> str:
    return EMAIL.sub(EMAIL_PLACEHOLDER, text)


def scrub(envelope: Any) -> Any:
    """A copy of a raw envelope, row or recording: every `session_id` / `uuid` value replaced and
    every e-mail address in a string masked (any depth)."""
    out = copy.deepcopy(envelope)
    if isinstance(out, str):
        return mask_emails(out)
    todo = [out]
    while todo:
        item = todo.pop()
        if isinstance(item, dict):
            for key, value in item.items():
                if key in PLACEHOLDERS and value is not None:
                    item[key] = PLACEHOLDERS[key]
                elif isinstance(value, str):
                    item[key] = mask_emails(value)
                else:
                    todo.append(value)
        elif isinstance(item, list):
            for i, value in enumerate(item):
                if isinstance(value, str):
                    item[i] = mask_emails(value)
                else:
                    todo.append(value)
    return out


def scrub_source(text: str, placeholder: str = EMAIL_PLACEHOLDER) -> str:
    """`scrub`'s e-mail mask on stored text (JSON, JSON lines, HTML), everything else unchanged."""
    return _EMAIL_IN_SOURCE.sub(lambda m: placeholder if m.group(1) else m.group(0), text)


def scrub_dir(root: Path) -> list[Path]:
    """Mask the e-mail addresses in every UTF-8 file under an existing run dir, in place (refresh
    by overwrite). Files without an address are not written. Returns the files changed."""
    changed = []
    for path in sorted(Path(root).rglob("*")):
        if not path.is_file() or path.is_symlink():
            continue
        try:
            text = path.read_bytes().decode("utf-8")
        except UnicodeDecodeError:
            continue
        # in HTML the placeholder is written escaped, as the report writes it from a masked row
        mask = html.escape(EMAIL_PLACEHOLDER) if path.suffix == ".html" else EMAIL_PLACEHOLDER
        new = scrub_source(text, mask)
        if new != text:
            path.write_bytes(new.encode("utf-8"))
            changed.append(path)
    return changed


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
    """Counter file `calls.jsonl`; refuses call N+1 of a cap of N. Retries count too.

    Count and append happen under an exclusive `flock` on the counter file, so two processes on
    one file cannot both take the last call. A `refund` line (a call whose process never
    started) is appended, never removed: used = call lines - refund lines.
    """

    def __init__(self, path: Path, cap: int, clock: Callable[[], float] = time.time):
        self.path = Path(path)
        self.cap = cap
        self.clock = clock

    @staticmethod
    def _count(lines: list[str]) -> tuple[int, int]:
        """(calls used, lines) of the counter file text."""
        used = total = 0
        for line in lines:
            if not line.strip():
                continue
            total += 1
            try:
                refund = json.loads(line).get("kind") == "refund"
            except (ValueError, AttributeError):
                refund = False
            used += -1 if refund else 1
        return used, total

    def used(self) -> int:
        if not self.path.is_file():
            return 0
        return self._count(self.path.read_text(encoding="utf-8").splitlines())[0]

    def _append(self, entry_for: Callable[[int, int], dict[str, Any] | None]) -> dict[str, Any]:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("a+", encoding="utf-8") as fh:
            fcntl.flock(fh, fcntl.LOCK_EX)  # released when the file is closed
            fh.seek(0)
            used, total = self._count(fh.read().splitlines())
            entry = entry_for(used, total)
            if entry is None:
                raise BudgetExceeded(f"live-call cap {self.cap} reached ({self.path.name})")
            fh.write(json.dumps(entry, sort_keys=True) + "\n")
            fh.flush()
        return entry

    def spend(self, kind: str, **info: Any) -> int:
        if self.used() >= self.cap:  # fail fast, also without creating the file
            raise BudgetExceeded(f"live-call cap {self.cap} reached ({self.path.name})")

        def entry(used: int, total: int) -> dict[str, Any] | None:
            if used >= self.cap:
                return None
            return {"n": total + 1, "ts": round(self.clock(), 3), "kind": kind, **info}

        return self._append(entry)["n"]

    def refund(self, n: int, reason: str) -> None:
        """Give back call n: its process never started, so nothing was spent."""
        self._append(
            lambda used, total: {
                "n": total + 1,
                "ts": round(self.clock(), 3),
                "kind": "refund",
                "refunds": n,
                "reason": reason,
            }
        )

    def note(self, n: int, **info: Any) -> None:
        """Append the outcome of call n (does not count as a call)."""
        with self.path.with_name("calls-outcome.jsonl").open("a", encoding="utf-8") as fh:
            fh.write(json.dumps({"n": n, **info}, sort_keys=True) + "\n")


class Guard:
    """Stop rule shared by the fresh providers of one command (one session per case).

    An error envelope (for example a logged-out CLI) stops at once; so does a provider that
    cannot start. After `max_errors` provider errors in a row the next one stops the run, so a
    dead provider costs a few calls, not the budget.
    """

    def __init__(self, max_errors: int = 3):
        self.max_errors = max_errors
        self.streak = 0

    def wrap(self, provider: Provider) -> Provider:
        return Guarded(provider, self)


class Guarded:
    def __init__(self, inner: Provider, guard: Guard):
        self.inner = inner
        self.guard = guard
        self.name = inner.name
        self.model = inner.model

    def complete(self, prompt: str, system: str | None = None) -> Completion:
        try:
            done = self.inner.complete(prompt, system)
        except StopRun:
            raise
        except ProviderError as exc:
            self.guard.streak += 1
            if self.guard.streak >= self.guard.max_errors:
                raise ProviderDown(f"{self.guard.streak} provider errors in a row: {exc}") from exc
            raise
        if done.is_error:
            raise ProviderDown(f"{self.name} returned an error envelope", completion=done)
        self.guard.streak = 0
        return done
