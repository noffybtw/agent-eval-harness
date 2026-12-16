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
from .graders.judge import JUDGE_PROMPT_VERSION, has_verdict, judge
from .graders.rules import grade_rules
from .providers import Completion, Provider, StopRun, scrub
from .results import RESULTS, append_row, load_meta, load_rows, restatus, write_rows
from .targets import Target


class RunError(RuntimeError):
    """The run cannot start or continue (existing results without --resume, other suite)."""


# run.json keys a resumed run must share with the run it continues
SAME_ON_RESUME = ("suite", "provider", "model", "prompt_version", "target")


def utc_now() -> str:
    return dt.datetime.now(dt.UTC).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


@dataclass(frozen=True)
class RunSummary:
    run_dir: Path
    ran: int
    skipped: int
    stopped: bool
    reason: str = ""  # why it stopped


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
            "envelope": scrub(done.raw),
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
    if has_verdict(row.get("judge")):
        return  # a verdict already paid for is kept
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
    retry_errors: bool = False,
) -> RunSummary:
    """retry_errors: also run again the cases whose row holds a target error (implies resume);
    the new row replaces the old one, finished rows stay."""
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
    old_rows: list[dict[str, Any]] = []
    retry_ids: set[str] = set()
    if results.exists():
        if not (resume or retry_errors):
            raise RunError(f"{run_id}: results already exist; use --resume or a new --run-id")
        old = load_meta(run_dir)
        if old.get("suite") not in (None, suite.suite):
            raise RunError(f"{run_id}: results belong to suite {old.get('suite')!r}")
        for key in SAME_ON_RESUME:
            if key in old and old[key] != meta[key]:
                raise RunError(
                    f"{run_id}: results were made with {key} {old[key]!r}, not {meta[key]!r}"
                )
        old_rows = load_rows(results)
        if retry_errors:
            retry_ids = {r["case_id"] for r in old_rows if r.get("error")}
        done_ids = {r["case_id"] for r in old_rows} - retry_ids
    if not meta_path.is_file():  # a resumed run keeps the run.json it was started with
        meta_path.write_text(json.dumps(meta, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    log = EnvelopeLog(run_dir / "envelopes.jsonl", clock, suite.suite)
    ran = 0

    def stop(reason: str) -> RunSummary:
        return RunSummary(run_dir, ran, len(done_ids), True, reason)

    def save(row: dict[str, Any]) -> None:
        if row["case_id"] in retry_ids:
            old_rows[:] = [row if r["case_id"] == row["case_id"] else r for r in old_rows]
            write_rows(results, old_rows)
        else:
            append_row(results, row)

    for case in suite.cases:
        if case.id in done_ids:
            continue
        result = target.run(case.input, provider_factory, timeout_s)
        done = result.completion
        if result.stop:
            if done is not None:
                log.add(case.id, "target", model, done)  # keep the envelope that stopped it
            return stop(result.error or "stopped")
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
        reason = ""
        if judge_provider is not None:
            try:
                _judge_row(row, case, suite, judge_provider, log)
            except StopRun as exc:  # the paid target answer is kept; `aeh grade` judges it later
                row["judge"], reason = None, str(exc)
        save(restatus(row))
        ran += 1
        if reason:
            return stop(reason)
    return RunSummary(run_dir, ran, len(done_ids), False)


def grade_run(
    run_dir: Path,
    suite: Suite,
    judge_provider: Provider | None,
    clock: Callable[[], str] = utc_now,
    only: set[str] | None = None,
) -> list[dict[str, Any]]:
    """Re-grade rules from the suite and (with a judge provider) judge every row; overwrite.

    A row that already holds a pass/fail verdict of this judge prompt is not judged again. At
    the cap (or a dead provider) the rows judged so far are written, the rest stay as they were,
    and the StopRun is raised again (the command exits 1)."""
    run_dir = Path(run_dir)
    rows = load_rows(run_dir)
    by_id = {c.id: c for c in suite.cases}
    log = EnvelopeLog(run_dir / "envelopes.jsonl", clock, suite.suite)
    for row in rows:
        if row["case_id"] not in by_id:
            raise RunError(f"case {row['case_id']!r} is not in suite {suite.suite!r}")
    stopped: StopRun | None = None
    for i, old in enumerate(rows):
        case = by_id[old["case_id"]]
        row = dict(old)
        row["checks"] = [c.to_dict() for c in grade_rules(row.get("output") or "", case.checks)]
        if judge_provider is not None and (only is None or case.id in only):
            try:
                _judge_row(row, case, suite, judge_provider, log)
            except StopRun as exc:
                stopped = exc
                break
        rows[i] = restatus(row)
    write_rows(run_dir / RESULTS, rows)
    if stopped is not None:
        raise stopped
    return rows
