"""fake provider: deterministic scripted answers in the claude CLI success envelope shape.

ENVELOPE has the top-level keys, nesting and key order of a live claude CLI success envelope
(the synthetic copy is tests/fixtures/captured/claude-cli-success.synthetic.json); every value is
invented. A contract test fails if the key sets drift apart.
"""

from __future__ import annotations

import copy
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

from .base import Completion, ProviderError, parse_result

FAKE_MODEL = "fake-model"

_COUNTERS = {
    "input_tokens": 0,
    "cache_creation_input_tokens": 0,
    "cache_read_input_tokens": 0,
    "output_tokens": 0,
}

ENVELOPE: dict[str, Any] = {
    "duration_api_ms": 0,
    "stop_reason": "end_turn",
    "session_id": "aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeee1",
    "total_cost_usd": 0.0,
    "usage": {
        **_COUNTERS,
        "output_tokens_details": {"thinking_tokens": 0},
        "server_tool_use": {"web_search_requests": 0, "web_fetch_requests": 0},
        "service_tier": "standard",
        "cache_creation": {"ephemeral_1h_input_tokens": 0, "ephemeral_5m_input_tokens": 0},
        "inference_geo": "placeholder-geo",
        "iterations": [
            {
                "input_tokens": 0,
                "output_tokens": 0,
                "cache_read_input_tokens": 0,
                "cache_creation_input_tokens": 0,
                "cache_creation": {"ephemeral_5m_input_tokens": 0, "ephemeral_1h_input_tokens": 0},
                "type": "placeholder-iteration",
            }
        ],
        "speed": "standard",
        "fallback_credit": None,
    },
    "modelUsage": {
        FAKE_MODEL: {
            "inputTokens": 0,
            "outputTokens": 0,
            "cacheReadInputTokens": 0,
            "cacheCreationInputTokens": 0,
            "webSearchRequests": 0,
            "costUSD": 0.0,
            "contextWindow": 1000,
            "maxOutputTokens": 100,
            "thinkingTokens": 0,
            "cacheCreationEphemeral5mInputTokens": 0,
            "cacheCreationEphemeral1hInputTokens": 0,
            "canonicalModel": FAKE_MODEL,
            "provider": "placeholder-provider",
            "costBasis": "placeholder-basis",
        }
    },
    "permission_denials": [],
    "terminal_reason": "completed",
    "fast_mode_state": "off",
    "fast_mode_disabled_reason": "sdk_opt_in_required",
    "subagent_stats": {
        "spawned": 0,
        "requested": {"background": 0, "foreground": 0, "unset": 0},
        "started_in_background": 0,
        "max_depth": 0,
        "spawned_by_subagents": 0,
        "completed": 0,
        "failed": 0,
        "killed": {"parent": 0, "user": 0, "system": 0},
        "refused": {"depth_limit": 0, "concurrency_limit": 0, "budget": 0},
        "by_type": {},
    },
    "safety_stops": 0,
    "is_error": False,
    "num_turns": 1,
    "subtype": "success",
    "api_error_status": None,
    "result": "",
    "ttft_ms": 0,
    "type": "result",
    "duration_ms": 0,
    "uuid": "aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeee2",
    "ttft_stream_ms": 0,
    "time_to_request_ms": 0,
    "first_content_frame_ms": 0,
    "queued_turn_count": 0,
    "result_index": 0,
}


@dataclass(frozen=True)
class Rule:
    """Reply `reply` when `when` is in the prompt and `system` (if set) is in the system prompt."""

    when: str
    reply: str
    system: str | None = None

    def matches(self, prompt: str, system: str | None) -> bool:
        if self.when not in prompt:
            return False
        return self.system is None or (system is not None and self.system in system)


def load_script(path: Path) -> tuple[list[Rule], str | None]:
    """A script file: `rules` (when / system / reply) and an optional `default` reply."""
    try:
        data = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, yaml.YAMLError) as exc:
        raise ProviderError(f"fake script {Path(path).name}: {type(exc).__name__}") from exc
    rules = data.get("rules") if isinstance(data, dict) else None
    if not isinstance(rules, list):
        raise ProviderError(f"fake script {Path(path).name}: a top-level 'rules' list is required")
    out = []
    for i, r in enumerate(rules):
        if not isinstance(r, dict) or not isinstance(r.get("when"), str):
            raise ProviderError(f"fake script {Path(path).name}: rule {i} needs a 'when' string")
        if not isinstance(r.get("reply"), str):
            raise ProviderError(f"fake script {Path(path).name}: rule {i} needs a 'reply' string")
        out.append(Rule(when=r["when"], reply=r["reply"], system=r.get("system")))
    default = data.get("default")
    if default is not None and not isinstance(default, str):
        raise ProviderError(f"fake script {Path(path).name}: default must be a string")
    return out, default


def envelope_for(prompt: str, text: str, model: str = FAKE_MODEL) -> dict[str, Any]:
    """A success envelope with deterministic counters: words in, words out, a latency formula."""
    env = copy.deepcopy(ENVELOPE)
    words_in, words_out = len(prompt.split()), len(text.split())
    env["result"] = text
    env["duration_ms"] = 40 + 2 * words_out
    env["duration_api_ms"] = 30 + 2 * words_out
    for counters in (env["usage"], env["usage"]["iterations"][0]):
        counters["input_tokens"] = words_in
        counters["output_tokens"] = words_out
    usage = env["modelUsage"].pop(FAKE_MODEL)
    usage.update(inputTokens=words_in, outputTokens=words_out, canonicalModel=model)
    env["modelUsage"][model] = usage
    return env


class FakeProvider:
    name = "fake"

    def __init__(
        self,
        answers: Mapping[str, str] | Callable[[str], str] | Sequence[Rule] | None = None,
        default: str = "ok",
        model: str = FAKE_MODEL,
    ):
        self.answers = answers if answers is not None else {}
        self.default = default
        self.model = model
        self.prompts: list[str] = []

    @classmethod
    def from_script(cls, path: Path, default: str = "ok") -> FakeProvider:
        rules, file_default = load_script(path)
        return cls(rules, default=file_default if file_default is not None else default)

    def _reply(self, prompt: str, system: str | None) -> str:
        if callable(self.answers):
            return self.answers(prompt)
        if isinstance(self.answers, Mapping):
            return self.answers.get(prompt, self.default)
        for rule in self.answers:
            if rule.matches(prompt, system):
                return rule.reply
        return self.default

    def complete(self, prompt: str, system: str | None = None) -> Completion:
        self.prompts.append(prompt)
        return parse_result(envelope_for(prompt, self._reply(prompt, system), self.model))
