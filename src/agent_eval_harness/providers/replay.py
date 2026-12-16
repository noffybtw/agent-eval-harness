"""replay provider: answers from committed recordings keyed by hash(model, system, prompt).

`Recorder` wraps a live provider and saves each raw envelope under the same key, so a live run
can be replayed offline later. Replay never falls back to a live call. A recording is
{"envelope": <raw, session_id/uuid replaced>, "model": <requested>, "ts": <UTC>}; a bare envelope
(older recordings) is read too.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
from collections.abc import Callable
from pathlib import Path

from .base import Completion, Provider, ProviderError, parse_result, scrub


def utc_now() -> str:
    return dt.datetime.now(dt.UTC).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


class ReplayMiss(ProviderError):
    """No recording for this (model, system, prompt); never falls back to a live call."""


def recording_key(model: str, system: str | None, prompt: str) -> str:
    blob = json.dumps([model, system, prompt], ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()


def save_recording(
    directory: Path,
    model: str,
    system: str | None,
    prompt: str,
    raw: dict,
    clock: Callable[[], str] = utc_now,
) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"{recording_key(model, system, prompt)}.json"
    entry = {"envelope": scrub(raw), "model": model, "ts": clock()}
    path.write_text(json.dumps(entry, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return path


def read_recording(path: Path) -> dict:
    data = json.loads(path.read_text(encoding="utf-8"))
    if isinstance(data, dict) and "type" not in data and isinstance(data.get("envelope"), dict):
        return data["envelope"]
    return data


class ReplayProvider:
    name = "replay"

    def __init__(self, directory: Path, model: str):
        self.directory = Path(directory)
        self.model = model

    def complete(self, prompt: str, system: str | None = None) -> Completion:
        path = self.directory / f"{recording_key(self.model, system, prompt)}.json"
        if not path.is_file():
            raise ReplayMiss(f"no recording {path.name} in {self.directory.name}")
        try:
            return parse_result(read_recording(path), self.model)
        except ValueError as exc:
            raise ProviderError(f"recording {path.name} is not a result envelope") from exc


class Recorder:
    """Pass-through provider that saves every raw envelope for a later replay."""

    def __init__(self, inner: Provider, directory: Path):
        self.inner = inner
        self.directory = Path(directory)
        self.name = inner.name
        self.model = inner.model

    def complete(self, prompt: str, system: str | None = None) -> Completion:
        done = self.inner.complete(prompt, system)
        if done.raw:
            save_recording(self.directory, self.model, system, prompt, done.raw)
        return done
