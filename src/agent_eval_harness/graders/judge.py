"""LLM judge: rubric -> JSON verdict. The prompt is versioned; a reply that is not the expected
JSON object is a judge error, which never counts as a pass."""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from dataclasses import asdict, dataclass
from importlib import resources
from typing import Any, Literal

from ..providers import Completion, Provider, ProviderError

JUDGE_PROMPT_VERSION = "judge-v1"
JUDGE_SYSTEM = "You are a strict grader. You answer with JSON only."
_SLOT = re.compile(r"\{(version|rubric|question|answer)\}")
_FENCE = re.compile(r"^```(?:json)?\s*\n(.*)\n```$", re.S)


@dataclass(frozen=True)
class JudgeVerdict:
    verdict: Literal["pass", "fail", "error"]
    reason: str
    score: float | None = None
    raw: str = ""
    prompt_version: str = JUDGE_PROMPT_VERSION
    cost_usd: float | None = None
    duration_ms: int | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def prompt_template() -> str:
    return resources.files(__package__).joinpath("judge_prompt.txt").read_text(encoding="utf-8")


def build_prompt(rubric: str, question: str, answer: str) -> str:
    """One pass over the template, so text inside the case or the answer is never substituted."""
    values = {
        "version": JUDGE_PROMPT_VERSION,
        "rubric": rubric,
        "question": question,
        "answer": answer,
    }
    return _SLOT.sub(lambda m: values[m.group(1)], prompt_template())


def parse_verdict(reply: Any) -> JudgeVerdict:
    """Strict: one JSON object (optionally in a ```json fence) with verdict pass|fail."""
    if not isinstance(reply, str):
        return JudgeVerdict("error", "judge error: reply is not text")
    text = reply.strip()
    fenced = _FENCE.match(text)
    if fenced:
        text = fenced.group(1).strip()
    try:
        data = json.loads(text)
    except (ValueError, RecursionError):
        return JudgeVerdict("error", "judge error: reply is not valid JSON", raw=reply[:2000])
    if not isinstance(data, dict):
        return JudgeVerdict("error", "judge error: reply is not a JSON object", raw=reply[:2000])
    verdict = data.get("verdict")
    if verdict not in ("pass", "fail"):
        return JudgeVerdict("error", "judge error: verdict is not pass or fail", raw=reply[:2000])
    score = data.get("score")
    if score is not None and (
        isinstance(score, bool) or not isinstance(score, int | float) or not 0 <= score <= 1
    ):
        return JudgeVerdict(
            "error", "judge error: score is not a number from 0 to 1", raw=reply[:2000]
        )
    reason = data.get("reason")
    return JudgeVerdict(
        verdict,
        reason if isinstance(reason, str) else "",
        float(score) if score is not None else None,
        raw=reply[:2000],
    )


def judge(
    provider: Provider,
    rubric: str,
    question: str,
    answer: str,
    on_completion: Callable[[Completion], None] | None = None,
) -> JudgeVerdict:
    try:
        done = provider.complete(build_prompt(rubric, question, answer), system=JUDGE_SYSTEM)
    except ProviderError as exc:
        return JudgeVerdict("error", f"judge error: {exc}")
    if on_completion is not None:
        on_completion(done)
    if done.is_error:
        return JudgeVerdict(
            "error", "judge error: provider reported an error", raw=done.text[:2000]
        )
    v = parse_verdict(done.text)
    return JudgeVerdict(
        v.verdict, v.reason, v.score, v.raw, v.prompt_version, done.cost_usd, done.duration_ms
    )


@dataclass(frozen=True)
class CalibrationResult:
    rows: list[dict[str, Any]]

    @property
    def total(self) -> int:
        return len(self.rows)

    @property
    def agreed(self) -> int:
        return sum(1 for r in self.rows if r["judge"]["verdict"] == r["label"])

    @property
    def judge_errors(self) -> int:
        return sum(1 for r in self.rows if r["judge"]["verdict"] == "error")


def calibrate(provider: Provider, items: list[Any]) -> CalibrationResult:
    """Judge every labelled answer; a judge error never agrees with a label."""
    rows = []
    for item in items:
        v = judge(provider, item.rubric, item.question, item.answer)
        rows.append({"id": item.id, "label": item.label, "judge": v.to_dict()})
    return CalibrationResult(rows)
