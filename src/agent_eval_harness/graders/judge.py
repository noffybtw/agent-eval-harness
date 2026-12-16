"""LLM judge: rubric -> JSON verdict. The prompt is versioned; a reply that is not the expected
JSON object is a judge error, which never counts as a pass."""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from dataclasses import asdict, dataclass
from importlib import resources
from typing import Any, Literal

from ..providers import Completion, Provider, ProviderError, StopRun

JUDGE_PROMPT_VERSION = "judge-v1"
JUDGE_SYSTEM = "You are a strict grader. You answer with JSON only."
_SLOT = re.compile(r"\{(version|rubric|question|answer)\}")
_FENCE = re.compile(r"^```(?:json)?\s*\n(.*)\n```$", re.S)
_TAGS = ("rubric", "question", "answer")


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
    """One pass over the template, so text inside the case or the answer is never substituted.

    A closing tag of a slot inside a value is written as `&lt;/tag>`, so an answer cannot end
    its own <answer> block and speak to the judge from outside it."""

    def fence(text: str) -> str:
        for tag in _TAGS:
            text = re.sub(rf"</(\s*{tag})", r"&lt;/\1", text, flags=re.I)
        return text

    values = {
        "version": JUDGE_PROMPT_VERSION,
        "rubric": fence(rubric),
        "question": fence(question),
        "answer": fence(answer),
    }
    return _SLOT.sub(lambda m: values[m.group(1)], prompt_template())


def _no_duplicates(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    keys = [k for k, _ in pairs]
    if len(keys) != len(set(keys)):
        raise ValueError("duplicate key")
    return dict(pairs)


def parse_verdict(reply: Any) -> JudgeVerdict:
    """Strict: one JSON object (optionally in a ```json fence) with verdict pass|fail."""
    if not isinstance(reply, str):
        return JudgeVerdict("error", "judge error: reply is not text")
    text = reply.strip()
    fenced = _FENCE.match(text)
    if fenced:
        text = fenced.group(1).strip()
    try:
        data = json.loads(text, object_pairs_hook=_no_duplicates)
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
    except StopRun:
        raise  # the cap or a dead provider: no verdict, the caller stops (never an error row)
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


def has_verdict(judged: Any) -> bool:
    """A paid pass/fail verdict of the current judge prompt: kept, never asked again."""
    return (
        isinstance(judged, dict)
        and judged.get("verdict") in ("pass", "fail")
        and judged.get("prompt_version") == JUDGE_PROMPT_VERSION
    )


@dataclass(frozen=True)
class CalibrationResult:
    rows: list[dict[str, Any]]
    expected: int  # items in the calibration file; an item without a row is not judged
    stopped: str = ""

    @property
    def total(self) -> int:
        return self.expected

    @property
    def agreed(self) -> int:
        return sum(1 for r in self.rows if r["judge"]["verdict"] == r["label"])

    @property
    def judge_errors(self) -> int:
        return sum(1 for r in self.rows if r["judge"]["verdict"] == "error")

    @property
    def not_judged(self) -> int:
        return self.expected - len(self.rows)


def calibrate(
    provider: Provider,
    items: list[Any],
    done: dict[str, dict[str, Any]] | None = None,
    on_completion: Callable[[str, Completion], None] | None = None,
    on_row: Callable[[list[dict[str, Any]]], None] | None = None,
) -> CalibrationResult:
    """Judge every labelled answer; a judge error never agrees with a label.

    `done`: rows of an earlier run by item id; a row with a verdict for the same label is kept.
    At the cap (or a dead provider) the rows so far are returned with `stopped` set.
    """
    rows: list[dict[str, Any]] = []
    for item in items:
        old = (done or {}).get(item.id)
        if old and old.get("label") == item.label and has_verdict(old.get("judge")):
            rows.append(old)
            continue
        hook = (lambda c, i=item.id: on_completion(i, c)) if on_completion else None
        try:
            v = judge(provider, item.rubric, item.question, item.answer, on_completion=hook)
        except StopRun as exc:
            return CalibrationResult(rows, len(items), str(exc))
        rows.append({"id": item.id, "label": item.label, "judge": v.to_dict()})
        if on_row is not None:
            on_row(rows)
    return CalibrationResult(rows, len(items))
