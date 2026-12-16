"""OpenAI Chat Completions adapter over httpx (optional extra `openai`). Mocked only.

Shape source, read 2026-12-16:
https://developers.openai.com/api/reference/resources/chat/subresources/completions/methods/create
(request: POST /v1/chat/completions, `Authorization: Bearer`, `messages` with roles `developer` and
`user`; response: `object: "chat.completion"`, `choices[0].message.content` / `refusal`,
`finish_reason`, `usage.prompt_tokens` / `completion_tokens`). Never run against the live API.
The error body shape was not on that page: a non-2xx reply is reported with its status code and,
if present, `error.message`.
"""

from __future__ import annotations

import time
from typing import Any

from .anthropic_sdk import error_text
from .base import CallBudget, Completion, ProviderError

BASE_URL = "https://api.openai.com"


def parse_chat_completion(body: Any, requested_model: str) -> Completion:
    if not isinstance(body, dict) or body.get("object") != "chat.completion":
        raise ProviderError("openai: reply is not a chat.completion object")
    choices = body.get("choices")
    if not isinstance(choices, list) or not choices or not isinstance(choices[0], dict):
        raise ProviderError("openai: chat.completion without choices")
    message = choices[0].get("message")
    if not isinstance(message, dict):
        raise ProviderError("openai: first choice without a message")
    content, refusal = message.get("content"), message.get("refusal")
    is_error = not isinstance(content, str)
    text = content if isinstance(content, str) else (refusal if isinstance(refusal, str) else "")
    usage = body.get("usage") if isinstance(body.get("usage"), dict) else {}
    model = body.get("model") if isinstance(body.get("model"), str) else requested_model
    return Completion(
        text=text,
        is_error=is_error,
        cost_usd=None,
        duration_ms=None,
        usage=dict(usage),
        raw=body,
        model=model,
    )


class OpenAIProvider:
    name = "openai"

    def __init__(
        self,
        api_key: str,
        model: str,
        budget: CallBudget,
        base_url: str = BASE_URL,
        timeout_s: float = 120,
        client: Any = None,
    ):
        if not api_key:
            raise ProviderError("openai: no API key given")
        self.api_key = api_key
        self.model = model
        self.budget = budget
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
        messages = [{"role": "developer", "content": system}] if system is not None else []
        messages.append({"role": "user", "content": prompt})
        headers = {"Authorization": f"Bearer {self.api_key}", "Content-Type": "application/json"}
        start = time.perf_counter()
        try:
            resp = self._client().post(
                f"{self.base_url}/v1/chat/completions",
                json={"model": self.model, "messages": messages},
                headers=headers,
            )
        except Exception as exc:  # httpx transport errors, timeouts
            raise ProviderError(f"openai: request failed: {type(exc).__name__}") from exc
        try:
            data = resp.json()
        except ValueError:
            data = None
        if resp.status_code // 100 != 2:
            raise ProviderError("openai: " + error_text(resp.status_code, data))
        done = parse_chat_completion(data, self.model)
        ms = int((time.perf_counter() - start) * 1000)
        return Completion(**{**done.__dict__, "duration_ms": ms})
