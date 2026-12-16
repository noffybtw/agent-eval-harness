"""Python target: `module:function` called as function(text, provider=..., **kwargs).

The function returns the answer text or a Completion. `path` (relative to the case file) is put
on sys.path first. The call runs in a worker thread so a timeout can be reported; a timed-out
call cannot be killed and keeps running in the background until it returns.
"""

from __future__ import annotations

import importlib
import sys
import threading
from collections.abc import Callable
from pathlib import Path
from typing import Any

from ..providers import BudgetExceeded, Completion, Provider, ProviderError, StopRun
from .base import Stopwatch, TargetResult


class PythonTarget:
    kind = "python"

    def __init__(self, ref: str, suite_dir: Path, path: str | None, kwargs: dict[str, Any]):
        self.ref = ref
        self.suite_dir = Path(suite_dir)
        self.path = path
        self.kwargs = dict(kwargs)
        self._fn: Callable[..., Any] | None = None

    def function(self) -> Callable[..., Any]:
        if self._fn is None:
            if self.path:
                where = str((self.suite_dir / self.path).resolve())
                if where not in sys.path:
                    sys.path.insert(0, where)
            module_name, _, attr = self.ref.partition(":")
            self._fn = getattr(importlib.import_module(module_name), attr)
        return self._fn

    def run(
        self, text: str, provider_factory: Callable[[], Provider], timeout_s: float
    ) -> TargetResult:
        watch = Stopwatch()
        try:
            fn = self.function()
        except (ImportError, AttributeError) as exc:
            return TargetResult("", f"cannot load {self.ref}: {type(exc).__name__}", watch.ms())
        box: dict[str, Any] = {}

        def call() -> None:
            try:
                box["value"] = fn(text, provider=provider_factory(), **self.kwargs)
            except BudgetExceeded as exc:
                box["error"], box["stop"] = f"budget: {exc}", True
            except StopRun as exc:  # dead provider: stop, no error row
                box["error"], box["stop"] = f"provider down: {exc}", True
                box["completion"] = exc.completion
            except ProviderError as exc:
                box["error"] = f"provider error: {exc}"
            except Exception as exc:  # the agent under test may raise anything
                # the type only: exception text may hold host paths or private values
                box["error"] = type(exc).__name__

        worker = threading.Thread(target=call, daemon=True)
        worker.start()
        worker.join(timeout_s)
        if worker.is_alive():
            return TargetResult("", "timeout", watch.ms())
        if "error" in box:
            return TargetResult(
                "", box["error"], watch.ms(), box.get("completion"), stop=box.get("stop", False)
            )
        value = box.get("value")
        if isinstance(value, Completion):
            err = "provider reported an error" if value.is_error else None
            return TargetResult(value.text, err, watch.ms(), value)
        if isinstance(value, str):
            return TargetResult(value, None, watch.ms())
        return TargetResult("", f"target returned {type(value).__name__}, not text", watch.ms())
