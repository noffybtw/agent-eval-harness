"""Run every case of a suite against a target: fresh provider session per case, timeout, resume.

Writes into the run dir:
  run.json         what ran (suite, expected case ids, provider, model, prompt version)
  results.jsonl    one row per finished case (rules graded at once, judge later or inline)
  envelopes.jsonl  every raw provider envelope, with `ts` (UTC) and `model` next to it: the claude
                   CLI envelope carries no timestamp, and a failed call names no model
"""

from __future__ import annotations

import datetime as dt
import json
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .cases import Case, Suite
from .graders.judge import JUDGE_PROMPT_VERSION, judge
from .graders.rules import grade_rules
from .providers import Completion, Provider
from .results import RESULTS, append_row, load_rows, restatus, write_rows
from .targets import Target


class RunError(RuntimeError):
    """The run cannot start or continue (existing results without --resume, other suite)."""


def utc_now() -> str:
    return dt.datetime.now(dt.UTC).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


@dataclass(frozen=True)
class RunSummary:
    run_dir: Path
    ran: int
    skipped: int
    stopped: bool


class EnvelopeLog:
    def __init__(self, path: Path, clock: Callable[[], str], project: str):
        self.path = Path(path)
        self.clock = clock
        self.project = project

    def add(self, case_id: str, kind: str, requested_model: str, done: Completion) -> None:
        if not done.raw:
            return
        entry = {
            "case_id": case_id,
            "envelope": done.raw,
            "kind": kind,
            "model": requested_model,
            "model_reported": done.model,
            "project": self.project,
            "ts": self.clock(),
        }
        with self.path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(entry, ensure_ascii=False, sort_keys=True) + "\n")


def _judge_row(
    row: dict[str, Any],
    case: Case,
    suite: Suite,
    judge_provider: Provider,
    log: EnvelopeLog,
) -> None:
    rubric = suite.rubric_for(case)
    if rubric is None or row.get("error"):
        row["judge"] = None
        return
    verdict = judge(
        judge_provider,
        rubric,
        case.input,
        row.get("output") or "",
        on_completion=lambda done: log.add(case.id, "judge", judge_provider.model, done),
    )
    row["judge"] = verdict.to_dict()


def run_suite(
    suite: Suite,
    target: Target,
    provider_factory: Callable[[], Provider],
    run_dir: Path,
    *,
    run_id: str,
    provider_name: str,
    model: str,
    prompt_version: str | None = None,
    timeout_s: float = 120,
    resume: bool = False,
    judge_provider: Provider | None = None,
    clock: Callable[[], str] = utc_now,
) -> RunSummary:
    run_dir = Path(run_dir)
    run_dir.mkdir(parents=True, exist_ok=True)
    results = run_dir / RESULTS
    meta_path = run_dir / "run.json"
    meta = {
        "run_id": run_id,
        "suite": suite.suite,
        "case_ids": suite.ids(),
        "provider": provider_name,
        "model": model,
        "prompt_version": prompt_version,
        "target": target.kind,
        "judge_prompt_version": JUDGE_PROMPT_VERSION if judge_provider else None,
    }
    done_ids: set[str] = set()
    if results.exists():
        if not resume:
            raise RunError(f"{run_id}: results already exist; use --resume or a new --run-id")
        old = json.loads(meta_path.read_text(encoding="utf-8")) if meta_path.is_file() else {}
        if old.get("suite") not in (None, suite.suite):
            raise RunError(f"{run_id}: results belong to suite {old.get('suite')!r}")
        done_ids = {r["case_id"] for r in load_rows(results)}
    meta_path.write_text(json.dumps(meta, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    log = EnvelopeLog(run_dir / "envelopes.jsonl", clock, suite.suite)
    ran = 0
    for case in suite.cases:
        if case.id in done_ids:
            continue
        result = target.run(case.input, provider_factory, timeout_s)
        if result.stop:
            return RunSummary(run_dir, ran, len(done_ids), True)
        done = result.completion
        if done is not None:
            log.add(case.id, "target", model, done)
        row: dict[str, Any] = {
            "run_id": run_id,
            "suite": suite.suite,
            "case_id": case.id,
            "input": case.input,
            "output": result.text,
            "error": result.error,
            "provider": provider_name,
            "model": model,
            "model_reported": done.model if done else None,
            "prompt_version": prompt_version,
            "target": target.kind,
            "ts": clock(),
            "latency_ms": result.latency_ms,
            "wall_ms": result.wall_ms,
            "cost_usd": done.cost_usd if done else None,
            "usage": done.usage if done else {},
            "checks": [c.to_dict() for c in grade_rules(result.text, case.checks)],
            "judge": None,
            "human": None,
            "tags": list(case.tags),
            "needs_human": case.human,
        }
        if judge_provider is not None:
            _judge_row(row, case, suite, judge_provider, log)
        append_row(results, restatus(row))
        ran += 1
    return RunSummary(run_dir, ran, len(done_ids), False)


def grade_run(
    run_dir: Path,
    suite: Suite,
    judge_provider: Provider | None,
    clock: Callable[[], str] = utc_now,
    only: set[str] | None = None,
) -> list[dict[str, Any]]:
    """Re-grade rules from the suite and (with a judge provider) judge every row; overwrite."""
    run_dir = Path(run_dir)
    rows = load_rows(run_dir)
    by_id = {c.id: c for c in suite.cases}
    log = EnvelopeLog(run_dir / "envelopes.jsonl", clock, suite.suite)
    for row in rows:
        case = by_id.get(row["case_id"])
        if case is None:
            raise RunError(f"case {row['case_id']!r} is not in suite {suite.suite!r}")
        row["checks"] = [c.to_dict() for c in grade_rules(row.get("output") or "", case.checks)]
        if judge_provider is not None and (only is None or case.id in only):
            _judge_row(row, case, suite, judge_provider, log)
        restatus(row)
    write_rows(run_dir / RESULTS, rows)
    return rows
