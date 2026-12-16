"""HTTP target: POST {"input": text} as JSON, read the answer from one field of the JSON reply."""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from collections.abc import Callable

from ..providers import Provider
from .base import Stopwatch, TargetResult


class HttpTarget:
    kind = "http"

    def __init__(self, url: str, field: str = "output"):
        if not url.startswith(("http://", "https://")):
            raise ValueError("http target needs an http:// or https:// url")
        self.url = url
        self.field = field

    def run(
        self, text: str, provider_factory: Callable[[], Provider], timeout_s: float
    ) -> TargetResult:
        watch = Stopwatch()
        req = urllib.request.Request(
            self.url,
            data=json.dumps({"input": text}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=timeout_s) as resp:
                body = resp.read()
        except urllib.error.HTTPError as exc:
            return TargetResult("", f"HTTP {exc.code}", watch.ms())
        except TimeoutError:
            return TargetResult("", "timeout", watch.ms())
        except urllib.error.URLError as exc:
            reason = (
                "timeout" if isinstance(exc.reason, TimeoutError) else type(exc.reason).__name__
            )
            return TargetResult(
                "", reason if reason == "timeout" else f"connection failed: {reason}", watch.ms()
            )
        except OSError as exc:
            return TargetResult("", f"connection failed: {type(exc).__name__}", watch.ms())
        try:
            data = json.loads(body.decode("utf-8"))
        except (UnicodeDecodeError, ValueError):
            return TargetResult("", "reply is not JSON", watch.ms())
        value = data.get(self.field) if isinstance(data, dict) else None
        if not isinstance(value, str):
            return TargetResult("", f"reply has no text field {self.field!r}", watch.ms())
        return TargetResult(value, None, watch.ms())
