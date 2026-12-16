"""Anthropic Messages API adapter over httpx (optional extra `anthropic`). Mocked only.

Shape source, read 2026-12-16: https://platform.claude.com/docs/en/api/messages/create
(request: POST /v1/messages, headers `anthropic-version: 2026-10-21` and `Authorization: Bearer`;
response: `type: "message"`, `content[]` blocks with `type: "text"`, `model`, `stop_reason`,
`usage.input_tokens` / `output_tokens` / cache counters). Never run against the live API.
The error body shape was not on that page: a non-2xx reply is reported with its status code and,
if present, `error.message`.
"""

from __future__ import annotations

import time
from typing import Any

from .base import CallBudget, Completion, ProviderError

API_VERSION = "2026-10-21"
BASE_URL = "https://api.anthropic.com"


def parse_message(body: Any, requested_model: str) -> Completion:
    if not isinstance(body, dict) or body.get("type") != "message":
        raise ProviderError("anthropic: reply is not a message object")
    blocks = body.get("content")
    if not isinstance(blocks, list):
        raise ProviderError("anthropic: message without a content list")
    text = "".join(
        b.get("text", "") for b in blocks if isinstance(b, dict) and b.get("type") == "text"
    )
    usage = body.get("usage") if isinstance(body.get("usage"), dict) else {}
    model = body.get("model") if isinstance(body.get("model"), str) else requested_model
    return Completion(
        text=text,
        is_error=False,
        cost_usd=None,
        duration_ms=None,
        usage=dict(usage),
        raw=body,
        model=model,
    )


def error_text(status: int, body: Any) -> str:
    """Status and error type only: the server message may quote the key or other private text."""
    err = body.get("error") if isinstance(body, dict) else None
    kind = err.get("type") if isinstance(err, dict) else None
    ok = isinstance(kind, str) and kind.replace("_", "").isalnum() and len(kind) <= 64
    return f"HTTP {status}" + (f": {kind}" if ok else "")


class AnthropicProvider:
    name = "anthropic"

    def __init__(
        self,
        api_key: str,
        model: str,
        budget: CallBudget,
        max_tokens: int = 1024,
        base_url: str = BASE_URL,
        timeout_s: float = 120,
        client: Any = None,
    ):
        if not api_key:
            raise ProviderError("anthropic: no API key given")
        self.api_key = api_key
        self.model = model
        self.budget = budget
        self.max_tokens = max_tokens
        self.base_url = base_url.rstrip("/")
        self.timeout_s = timeout_s
        self.client = client

    def _client(self):
        if self.client is None:
            import httpx  # optional extra

            self.client = httpx.Client(timeout=self.timeout_s)
        return self.client

    def complete(self, prompt: str, system: str | None = None) -> Completion:
        self.budget.spend("call", model=self.model, provider=self.name)
        body: dict[str, Any] = {
            "model": self.model,
            "max_tokens": self.max_tokens,
            "messages": [{"role": "user", "content": prompt}],
        }
        if system is not None:
            body["system"] = system
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "anthropic-version": API_VERSION,
            "content-type": "application/json",
        }
        start = time.perf_counter()
        try:
            resp = self._client().post(f"{self.base_url}/v1/messages", json=body, headers=headers)
        except Exception as exc:  # httpx transport errors, timeouts
            raise ProviderError(f"anthropic: request failed: {type(exc).__name__}") from exc
        try:
            data = resp.json()
        except ValueError:
            data = None
        if resp.status_code // 100 != 2:
            raise ProviderError("anthropic: " + error_text(resp.status_code, data))
        done = parse_message(data, self.model)
        ms = int((time.perf_counter() - start) * 1000)
        return Completion(**{**done.__dict__, "duration_ms": ms})
