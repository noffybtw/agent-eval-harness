"""replay provider: answers from committed recordings keyed by hash(model, system, prompt).

`Recorder` wraps a live provider and saves each raw envelope under the same key, so a live run
can be replayed offline later. Replay never falls back to a live call.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from .base import Completion, Provider, ProviderError, parse_result


class ReplayMiss(ProviderError):
    """No recording for this (model, system, prompt); never falls back to a live call."""


def recording_key(model: str, system: str | None, prompt: str) -> str:
    blob = json.dumps([model, system, prompt], ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()


def save_recording(directory: Path, model: str, system: str | None, prompt: str, raw: dict) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"{recording_key(model, system, prompt)}.json"
    path.write_text(json.dumps(raw, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return path


class ReplayProvider:
    name = "replay"

    def __init__(self, directory: Path, model: str):
        self.directory = Path(directory)
        self.model = model

    def complete(self, prompt: str, system: str | None = None) -> Completion:
        path = self.directory / f"{recording_key(self.model, system, prompt)}.json"
        if not path.is_file():
            raise ReplayMiss(f"no recording {path.name} in {self.directory.name}")
        return parse_result(json.loads(path.read_text(encoding="utf-8")), self.model)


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
