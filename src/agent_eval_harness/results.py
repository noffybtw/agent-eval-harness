"""results.jsonl rows: final status per case, totals (pass rate, cost, latency), load and save."""

from __future__ import annotations

import json
import math
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any

RESULTS = "results.jsonl"
STATUSES = ("pass", "fail", "error")


class ResultsError(ValueError):
    """A results file is missing or holds a line that is not a result row."""


def final_status(row: dict[str, Any]) -> tuple[str, str]:
    """(status, reason). Order: target error, failed rule, human verdict, judge verdict, pass.

    A judge error is an error, never a pass; a human verdict overrides the judge but not a rule.
    """
    if row.get("error"):
        return "error", f"target error: {row['error']}"
    failed = [c["label"] for c in row.get("checks") or [] if not c.get("passed")]
    if failed:
        return "fail", "rule failed: " + "; ".join(failed)
    human = row.get("human") or {}
    if human.get("verdict") in ("pass", "fail"):
        return human["verdict"], "human: " + (human.get("note") or human["verdict"])
    judge = row.get("judge")
    if judge:
        if judge.get("verdict") == "pass":
            return "pass", "judge: " + (judge.get("reason") or "pass")
        if judge.get("verdict") == "fail":
            return "fail", "judge: " + (judge.get("reason") or "fail")
        return "error", judge.get("reason") or "judge error"
    return "pass", "all rules passed" if row.get("checks") else "no checks"


def restatus(row: dict[str, Any]) -> dict[str, Any]:
    row["status"], row["reason"] = final_status(row)
    return row


def percentile(values: list[float], p: float) -> float | None:
    """Nearest-rank percentile; None for an empty list."""
    if not values:
        return None
    ordered = sorted(values)
    rank = max(1, math.ceil(p / 100 * len(ordered)))
    return ordered[rank - 1]


def row_cost(row: dict[str, Any]) -> float | None:
    """Target cost plus judge cost; None when neither is known."""
    parts = [row.get("cost_usd"), (row.get("judge") or {}).get("cost_usd")]
    known = [p for p in parts if isinstance(p, int | float) and not isinstance(p, bool)]
    return sum(known) if known else None


@dataclass(frozen=True)
class Totals:
    cases: int
    passed: int
    failed: int
    errors: int
    cost_usd: float
    cost_unknown: int
    latency_p50_ms: float | None
    latency_p95_ms: float | None

    @property
    def pass_rate(self) -> float:
        return self.passed / self.cases if self.cases else 0.0


def totals(rows: list[dict[str, Any]]) -> Totals:
    statuses = [final_status(r)[0] for r in rows]
    costs = [row_cost(r) for r in rows]
    lat = [
        float(r["latency_ms"])
        for r in rows
        if isinstance(r.get("latency_ms"), int | float)
        and not isinstance(r.get("latency_ms"), bool)
    ]
    return Totals(
        cases=len(rows),
        passed=statuses.count("pass"),
        failed=statuses.count("fail"),
        errors=statuses.count("error"),
        cost_usd=round(sum(c for c in costs if c is not None), 6),
        cost_unknown=sum(1 for c in costs if c is None),
        latency_p50_ms=percentile(lat, 50),
        latency_p95_ms=percentile(lat, 95),
    )


def results_path(run: Path) -> Path:
    run = Path(run)
    return run / RESULTS if run.is_dir() else run


def load_rows(run: Path) -> list[dict[str, Any]]:
    path = results_path(run)
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise ResultsError(f"cannot read results {path.name}: {type(exc).__name__}") from exc
    rows = []
    for n, line in enumerate(text.splitlines(), 1):
        if not line.strip():
            continue
        try:
            row = json.loads(line)
        except ValueError as exc:
            raise ResultsError(f"{path.name}:{n}: not JSON") from exc
        if not isinstance(row, dict) or not isinstance(row.get("case_id"), str):
            raise ResultsError(f"{path.name}:{n}: not a result row (no case_id)")
        rows.append(row)
    ids = [r["case_id"] for r in rows]
    if len(ids) != len(set(ids)):
        raise ResultsError(f"{path.name}: duplicate case_id")
    return rows


def dump_row(row: dict[str, Any]) -> str:
    return json.dumps(row, ensure_ascii=False, sort_keys=True)


def append_row(path: Path, row: dict[str, Any]) -> None:
    with Path(path).open("a", encoding="utf-8") as fh:
        fh.write(dump_row(row) + "\n")


def write_rows(path: Path, rows: list[dict[str, Any]]) -> None:
    """Refresh a results file by overwrite (write a sibling, then os.replace onto it)."""
    path = Path(path)
    tmp = path.with_name(path.name + ".new")
    tmp.write_text("".join(dump_row(r) + "\n" for r in rows), encoding="utf-8")
    os.replace(tmp, path)


def raw_value(path: Path) -> str:
    """The RESULTS.md value a raw file backs: `passed/cases` of a run, `N` of a pytest log's
    `N passed` line, or the code of a saved `gate exit: N` line."""
    import re

    path = Path(path)
    if path.is_dir() or path.name == RESULTS:
        t = totals(load_rows(path))
        return f"{t.passed}/{t.cases}"
    text = path.read_text(encoding="utf-8")
    m = re.search(r"^(\d+) passed\b", text, re.M) or re.search(r"\b(\d+) passed in ", text)
    if m:
        return m.group(1)
    m = re.search(r"^gate exit: (\d+)$", text, re.M)
    if m:
        return m.group(1)
    raise ResultsError(f"{path.name}: no value found")
