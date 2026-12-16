"""Anthropic and OpenAI adapters against respx mocks built from the official reference shapes."""

from __future__ import annotations

import json

import httpx
import pytest
import respx
from conftest import DOCS

from agent_eval_harness.providers import BudgetExceeded, CallBudget, ProviderError
from agent_eval_harness.providers.anthropic_sdk import API_VERSION, AnthropicProvider
from agent_eval_harness.providers.openai_sdk import OpenAIProvider

A_URL = "https://api.anthropic.com/v1/messages"
O_URL = "https://api.openai.com/v1/chat/completions"


def doc(name):
    return json.loads((DOCS / name).read_text())


def budget(tmp_path, cap=5):
    return CallBudget(tmp_path / "calls.jsonl", cap)


@respx.mock
def test_anthropic_request_and_parse(tmp_path):
    route = respx.post(A_URL).mock(
        return_value=httpx.Response(200, json=doc("anthropic-message.json"))
    )
    p = AnthropicProvider("test-key", "claude-sonnet-5-5", budget(tmp_path))
    done = p.complete("When can I return it?", system="be brief")
    req = route.calls.last.request
    assert req.headers["anthropic-version"] == API_VERSION
    assert req.headers["authorization"] == "Bearer test-key"
    body = json.loads(req.content)
    assert body["messages"] == [{"role": "user", "content": "When can I return it?"}]
    assert body["system"] == "be brief" and body["model"] == "claude-sonnet-5-5"
    assert done.text == "Returns are accepted within 30 days of delivery."
    assert done.usage["input_tokens"] == 42 and done.model == "claude-sonnet-5-5"
    assert done.is_error is False and done.cost_usd is None
    assert p.budget.used() == 1


@respx.mock
def test_anthropic_http_error_is_provider_error_with_status_and_type_only(tmp_path):
    body = {"error": {"type": "authentication_error", "message": "bad key sk-ant-XYZ"}}
    respx.post(A_URL).mock(return_value=httpx.Response(401, json=body))
    with pytest.raises(ProviderError, match="HTTP 401: authentication_error$") as exc:
        AnthropicProvider("k", "m", budget(tmp_path)).complete("hi")
    assert "bad key" not in str(exc.value) and "sk-ant" not in str(exc.value)


@respx.mock
def test_anthropic_reply_of_wrong_shape_is_provider_error(tmp_path):
    respx.post(A_URL).mock(return_value=httpx.Response(200, json={"object": "chat.completion"}))
    with pytest.raises(ProviderError, match="not a message"):
        AnthropicProvider("k", "m", budget(tmp_path)).complete("hi")


@respx.mock
def test_openai_request_and_parse(tmp_path):
    route = respx.post(O_URL).mock(
        return_value=httpx.Response(200, json=doc("openai-chat-completion.json"))
    )
    done = OpenAIProvider("test-key", "gpt-6.2-sol", budget(tmp_path)).complete("q", system="s")
    body = json.loads(route.calls.last.request.content)
    assert body["messages"] == [
        {"role": "developer", "content": "s"},
        {"role": "user", "content": "q"},
    ]
    assert route.calls.last.request.headers["authorization"] == "Bearer test-key"
    assert done.text == "Standard shipping takes 3-5 business days."
    assert done.usage["prompt_tokens"] == 40 and done.model == "gpt-6.2-sol"


@respx.mock
def test_openai_refusal_is_an_error_completion(tmp_path):
    body = doc("openai-chat-completion.json")
    body["choices"][0]["message"].update(content=None, refusal="I cannot help with that.")
    respx.post(O_URL).mock(return_value=httpx.Response(200, json=body))
    done = OpenAIProvider("k", "m", budget(tmp_path)).complete("q")
    assert done.is_error is True and done.text == "I cannot help with that."


@respx.mock
def test_openai_server_error_and_transport_error(tmp_path):
    respx.post(O_URL).mock(side_effect=[httpx.Response(500, text="oops"), httpx.ConnectError("x")])
    p = OpenAIProvider("k", "m", budget(tmp_path))
    with pytest.raises(ProviderError, match="HTTP 500"):
        p.complete("q")
    with pytest.raises(ProviderError, match="request failed: ConnectError"):
        p.complete("q")


@respx.mock
def test_budget_refuses_before_any_request(tmp_path):
    route = respx.post(A_URL).mock(
        return_value=httpx.Response(200, json=doc("anthropic-message.json"))
    )
    with pytest.raises(BudgetExceeded):
        AnthropicProvider("k", "m", budget(tmp_path, cap=0)).complete("hi")
    assert not route.called


def test_missing_key_is_refused(tmp_path):
    with pytest.raises(ProviderError, match="no API key"):
        OpenAIProvider("", "m", budget(tmp_path))
