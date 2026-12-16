"""claude-cli provider: one `claude -p` call per completion (CONVENTIONS 5.1).

Flags confirmed with `claude --help` of claude CLI 2.1.299 on 2026-12-15:
  -p / --print, --model, --output-format json, --tools "" (disable all built-in tools),
  --strict-mcp-config + --mcp-config '{"mcpServers":{}}' (no MCP servers), --restricted (ignores
  user, project and local settings files), --safe-mode (no CLAUDE.md, skills, plugins, hooks),
  --disable-slash-commands, --no-session-persistence. The prompt goes on stdin; each call runs in
  a fresh empty temp directory (left in place) so no project memory or settings leak in.
--system-prompt replaces the CLI's default system prompt (help text; not seen live).
Envelope shapes: tests/fixtures/captured/ (synthetic values in the key structure of a live success
and a live auth-failure envelope, see the .meta.json files).
"""

from __future__ import annotations

import json
import subprocess
import tempfile
from collections.abc import Callable
from typing import Any

from .base import CallBudget, Completion, ProviderDown, ProviderError, parse_result

MODEL = "claude-sonnet-5-5"
BASE_ARGS = (
    "-p",
    "--output-format",
    "json",
    "--tools",
    "",
    "--strict-mcp-config",
    "--mcp-config",
    '{"mcpServers":{}}',
    "--restricted",
    "--safe-mode",
    "--disable-slash-commands",
    "--no-session-persistence",
)


class ClaudeCliProvider:
    name = "claude-cli"

    def __init__(
        self,
        budget: CallBudget,
        model: str = MODEL,
        timeout_s: float = 180,
        executable: str = "claude",
        runner: Callable[..., Any] = subprocess.run,
        workdir_factory: Callable[[], str] = lambda: tempfile.mkdtemp(prefix="claude-cli-"),
    ):
        self.budget = budget
        self.model = model
        self.timeout_s = timeout_s
        self.executable = executable
        self.runner = runner
        self.workdir_factory = workdir_factory
        self.retries = 1  # `aeh preflight` sets 0: exactly one counted call

    def argv(self, system: str | None = None) -> list[str]:
        args = [self.executable, *BASE_ARGS, "--model", self.model]
        if system is not None:
            args += ["--system-prompt", system]
        return args

    def _attempt(self, prompt: str, system: str | None, kind: str) -> Completion | None:
        n = self.budget.spend(kind, model=self.model)
        try:
            proc = self.runner(
                self.argv(system),
                input=prompt,
                capture_output=True,
                text=True,
                timeout=self.timeout_s,
                cwd=self.workdir_factory(),
                check=False,
            )
        except subprocess.TimeoutExpired:
            self.budget.note(n, outcome="timeout")
            return None
        except OSError as exc:  # binary missing or not executable: no process, nothing spent
            self.budget.refund(n, reason=type(exc).__name__)
            raise ProviderDown(f"cannot start {self.executable!r}: {type(exc).__name__}") from exc
        try:
            done = parse_result(json.loads(proc.stdout), self.model)
        except ValueError:
            self.budget.note(n, outcome="invalid-json", exit_code=proc.returncode)
            return None
        self.budget.note(n, outcome="error" if done.is_error else "ok", cost_usd=done.cost_usd)
        return done

    def complete(self, prompt: str, system: str | None = None) -> Completion:
        """One call; one retry only on timeout or empty/invalid JSON. Both count toward the cap."""
        done = self._attempt(prompt, system, "call")
        if done is None and self.retries:
            done = self._attempt(prompt, system, "retry")
        if done is None:
            raise ProviderError(f"claude CLI gave no valid JSON result ({1 + self.retries} tries)")
        return done
