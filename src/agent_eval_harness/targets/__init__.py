"""Target adapters: the agent under test as a command, a Python callable or an HTTP endpoint."""

from __future__ import annotations

from pathlib import Path

from ..cases import TargetSpec
from .base import Target, TargetResult
from .command import CommandTarget
from .http import HttpTarget
from .python import PythonTarget

__all__ = ["CommandTarget", "HttpTarget", "PythonTarget", "Target", "TargetResult", "make_target"]


def make_target(spec: TargetSpec, suite_dir: Path) -> Target:
    if spec.kind == "command":
        return CommandTarget(spec.argv or [], suite_dir)
    if spec.kind == "python":
        return PythonTarget(spec.ref or "", suite_dir, spec.path, spec.kwargs)
    return HttpTarget(spec.url or "", spec.field)
