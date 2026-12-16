"""LLM providers: fake (default), replay, claude-cli, anthropic, openai (CONVENTIONS 5.1)."""

from __future__ import annotations

import os
from pathlib import Path

from .base import BudgetExceeded, CallBudget, Completion, Provider, ProviderError, parse_result
from .claude_cli import MODEL as CLI_MODEL
from .claude_cli import ClaudeCliProvider
from .fake import FakeProvider
from .replay import Recorder, ReplayMiss, ReplayProvider

__all__ = [
    "BudgetExceeded",
    "CallBudget",
    "ClaudeCliProvider",
    "Completion",
    "FakeProvider",
    "PROVIDERS",
    "Provider",
    "ProviderError",
    "Recorder",
    "ReplayMiss",
    "ReplayProvider",
    "get_provider",
    "parse_result",
]

PROVIDERS = ("fake", "replay", "claude-cli", "anthropic", "openai")


def get_provider(
    name: str,
    *,
    model: str | None = None,
    calls_file: Path | None = None,
    cap: int = 0,
    recordings: Path | None = None,
    script: Path | None = None,
) -> Provider:
    """Build one provider. API keys come from the environment only for anthropic / openai."""
    if name == "fake":
        return FakeProvider.from_script(script) if script else FakeProvider()
    if name == "replay":
        if recordings is None:
            raise ProviderError("replay needs --recordings DIR")
        return ReplayProvider(recordings, model or CLI_MODEL)
    budget = CallBudget(calls_file or Path("results/tmp/calls.jsonl"), cap)
    if name == "claude-cli":
        return ClaudeCliProvider(budget, model=model or CLI_MODEL)
    if name == "anthropic":
        from .anthropic_sdk import AnthropicProvider

        if not model:
            raise ProviderError("anthropic needs --model")
        return AnthropicProvider(os.environ.get("ANTHROPIC_API_KEY", ""), model, budget)
    if name == "openai":
        from .openai_sdk import OpenAIProvider

        if not model:
            raise ProviderError("openai needs --model")
        return OpenAIProvider(os.environ.get("OPENAI_API_KEY", ""), model, budget)
    raise ProviderError(f"unknown provider {name!r}")
