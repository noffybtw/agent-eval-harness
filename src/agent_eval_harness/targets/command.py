"""Command target: the case input goes to stdin, stdout is the answer. Fresh temp cwd per case.

argv items may hold `{python}` (this interpreter) and `{suite_dir}` (folder of the case file).
"""

from __future__ import annotations

import subprocess
import sys
import tempfile
from collections.abc import Callable
from pathlib import Path

from ..providers import Provider
from .base import Stopwatch, TargetResult, redact_paths


class CommandTarget:
    kind = "command"

    def __init__(self, argv: list[str], suite_dir: Path, runner: Callable = subprocess.run):
        self.argv = list(argv)
        self.suite_dir = Path(suite_dir)
        self.runner = runner

    def resolved_argv(self) -> list[str]:
        subs = {"{python}": sys.executable, "{suite_dir}": str(self.suite_dir.resolve())}
        out = []
        for arg in self.argv:
            for key, value in subs.items():
                arg = arg.replace(key, value)
            out.append(arg)
        return out

    def run(
        self, text: str, provider_factory: Callable[[], Provider], timeout_s: float
    ) -> TargetResult:
        watch = Stopwatch()
        try:
            proc = self.runner(
                self.resolved_argv(),
                input=text,
                capture_output=True,
                text=True,
                timeout=timeout_s,
                cwd=tempfile.mkdtemp(prefix="aeh-case-"),
                check=False,
            )
        except subprocess.TimeoutExpired:
            return TargetResult("", "timeout", watch.ms())
        except OSError as exc:
            return TargetResult("", f"cannot start command: {type(exc).__name__}", watch.ms())
        if proc.returncode != 0:
            tail = (proc.stderr or "").strip().splitlines()[-1:] or [""]
            return TargetResult(
                proc.stdout or "",
                f"exit {proc.returncode}: {redact_paths(tail[0])[:200]}",
                watch.ms(),
            )
        return TargetResult((proc.stdout or "").rstrip("\n"), None, watch.ms())
