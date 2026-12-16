"""Toy support agent under test: one system prompt (v1 or v2) plus the customer message."""

from __future__ import annotations

from pathlib import Path

HERE = Path(__file__).parent


def system_prompt(prompt_version: str = "v2") -> str:
    if prompt_version not in ("v1", "v2"):
        raise ValueError(f"unknown prompt version {prompt_version!r}")
    text = (HERE / "prompts" / f"{prompt_version}.txt").read_text(encoding="utf-8")
    return text.replace("{policy}", (HERE / "kb.md").read_text(encoding="utf-8"))


def answer(question: str, provider, prompt_version: str = "v2"):
    """Return the provider's Completion for one customer message (fresh provider per case)."""
    return provider.complete(question, system=system_prompt(prompt_version))
