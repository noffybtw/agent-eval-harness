"""claude-cli provider against a fake runner that returns the synthetic CLI envelopes."""

from __future__ import annotations

import json
import subprocess

import pytest
from conftest import BAD, CAPTURED, load_captured

from agent_eval_harness.providers import (
    BudgetExceeded,
    CallBudget,
    ClaudeCliProvider,
    FakeProvider,
    ProviderError,
)
from agent_eval_harness.providers.fake import ENVELOPE

SUCCESS = "claude-cli-success.synthetic.json"
ERROR = "claude-cli-error-auth.synthetic.json"


class Runner:
    """Stands in for subprocess.run; returns scripted stdout strings (or raises a timeout)."""

    def __init__(self, *outputs):
        self.outputs = list(outputs)
        self.calls = []

    def __call__(self, argv, **kw):
        self.calls.append((argv, kw))
        out = self.outputs.pop(0)
        if out is TimeoutError:
            raise subprocess.TimeoutExpired(argv, kw["timeout"])
        return subprocess.CompletedProcess(argv, 0, out, "")


def provider(tmp_path, runner, cap=5, clock=None):
    budget = CallBudget(tmp_path / "calls.jsonl", cap, **({"clock": clock} if clock else {}))
    dirs = iter(str(tmp_path / f"cwd{i}") for i in range(10))
    return ClaudeCliProvider(budget, runner=runner, workdir_factory=lambda: next(dirs))


def text(name):
    return (CAPTURED / name).read_text()


def test_argv_disables_tools_mcp_settings_and_persistence(tmp_path):
    argv = provider(tmp_path, Runner()).argv()
    assert argv[:2] == ["claude", "-p"]
    assert argv[argv.index("--model") + 1] == "claude-sonnet-5-5"
    assert argv[argv.index("--output-format") + 1] == "json"
    assert argv[argv.index("--tools") + 1] == ""
    assert argv[argv.index("--mcp-config") + 1] == '{"mcpServers":{}}'
    for flag in (
        "--strict-mcp-config",
        "--restricted",
        "--safe-mode",
        "--disable-slash-commands",
        "--no-session-persistence",
    ):
        assert flag in argv
    assert not [a for a in argv if "dangerously" in a or "bypass" in a]


def test_prompt_on_stdin_in_fresh_cwd_and_model_from_model_usage(tmp_path, clock):
    runner = Runner(text(SUCCESS))
    done = provider(tmp_path, runner, clock=clock).complete("secret prompt")
    argv, kw = runner.calls[0]
    assert kw["input"] == "secret prompt"
    assert "secret prompt" not in argv
    assert kw["cwd"] == str(tmp_path / "cwd0")
    assert done.text == "pong" and done.is_error is False
    assert done.cost_usd == pytest.approx(0.0123)
    assert done.usage["output_tokens"] == 5
    assert done.model == "claude-sonnet-5-5"


def test_synthetic_success_cost_equals_model_usage_cost():
    raw = load_captured(SUCCESS)
    assert sum(m["costUSD"] for m in raw["modelUsage"].values()) == pytest.approx(
        raw["total_cost_usd"]
    )
    assert (
        raw["usage"]["cache_creation"]["ephemeral_1h_input_tokens"]
        == raw["usage"]["cache_creation_input_tokens"]
    )


def test_auth_error_is_error_despite_subtype_success(tmp_path):
    raw = load_captured(ERROR)
    assert raw["subtype"] == "success" and raw["is_error"] is True
    done = provider(tmp_path, Runner(text(ERROR))).complete("hi")
    assert done.is_error is True
    assert "authenticate" in done.text
    assert done.cost_usd == 0
    assert done.model == "claude-sonnet-5-5"  # empty modelUsage: the requested model is kept


def test_bad_sample_truncated_json_is_retried_then_fails(tmp_path):
    bad = (BAD / "claude_cli_truncated.json").read_text()
    with pytest.raises(json.JSONDecodeError):
        json.loads(bad)
    p = provider(tmp_path, Runner(bad, bad))
    with pytest.raises(ProviderError):
        p.complete("hi")
    assert p.budget.used() == 2


def test_one_retry_after_invalid_json_counts_toward_cap(tmp_path):
    p = provider(tmp_path, Runner("", text(SUCCESS)))
    assert p.complete("hi").text == "pong"
    kinds = [json.loads(x)["kind"] for x in (tmp_path / "calls.jsonl").read_text().splitlines()]
    assert kinds == ["call", "retry"]


def test_timeout_is_retried_once(tmp_path):
    p = provider(tmp_path, Runner(TimeoutError, text(SUCCESS)))
    assert p.complete("hi").text == "pong"


def test_cap_refuses_before_running(tmp_path):
    runner = Runner(text(SUCCESS))
    p = provider(tmp_path, runner, cap=0)
    with pytest.raises(BudgetExceeded):
        p.complete("hi")
    assert runner.calls == []


def test_retry_stops_at_cap(tmp_path):
    runner = Runner("not json", text(SUCCESS))
    p = provider(tmp_path, runner, cap=1)
    with pytest.raises(BudgetExceeded):
        p.complete("hi")
    assert len(runner.calls) == 1


def key_paths(obj, prefix=""):
    out = []
    if isinstance(obj, dict):
        for k, v in obj.items():
            key = "<model>" if prefix == ".modelUsage" else k
            out.append(f"{prefix}.{key}")
            out += key_paths(v, f"{prefix}.{key}")
    elif isinstance(obj, list):
        for v in obj:
            out += key_paths(v, prefix + "[]")
    return out


def test_fake_envelope_has_the_key_structure_of_the_success_shape():
    assert key_paths(ENVELOPE) == key_paths(load_captured(SUCCESS))


def test_error_shape_keys_are_a_subset_of_the_success_shape():
    assert set(load_captured(ERROR)) <= set(ENVELOPE)


def test_fake_provider_is_deterministic():
    fake = FakeProvider({"a": "b"}, default="z")
    assert fake.complete("a").text == "b"
    assert fake.complete("other").text == "z"
    assert fake.complete("a") == fake.complete("a")
