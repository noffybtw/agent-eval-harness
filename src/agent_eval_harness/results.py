"""results.jsonl rows: final status per case, totals (pass rate, cost, latency), load and save."""

from __future__ import annotations

import json
import math
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .providers.base import scrub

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
    cases: int  # expected cases: a missing one counts as not passed
    passed: int
    failed: int
    errors: int
    cost_usd: float
    cost_unknown: int
    latency_p50_ms: float | None
    latency_p95_ms: float | None
    missing: tuple[str, ...] = ()

    @property
    def pass_rate(self) -> float:
        return self.passed / self.cases if self.cases else 0.0


def totals(rows: list[dict[str, Any]], expected: list[str] | None = None) -> Totals:
    """Totals over the expected ids (default: the rows' own ids) plus any extra row."""
    ids = [r["case_id"] for r in rows]
    want = list(dict.fromkeys([*(expected or []), *ids]))
    present = set(ids)
    statuses = [final_status(r)[0] for r in rows]
    costs = [row_cost(r) for r in rows]
    lat = [
        float(r["latency_ms"])
        for r in rows
        if isinstance(r.get("latency_ms"), int | float)
        and not isinstance(r.get("latency_ms"), bool)
    ]
    return Totals(
        cases=len(want),
        passed=statuses.count("pass"),
        failed=statuses.count("fail"),
        errors=statuses.count("error"),
        cost_usd=round(sum(c for c in costs if c is not None), 6),
        cost_unknown=sum(1 for c in costs if c is None),
        latency_p50_ms=percentile(lat, 50),
        latency_p95_ms=percentile(lat, 95),
        missing=tuple(i for i in want if i not in present),
    )


def results_path(run: Path) -> Path:
    run = Path(run)
    return run / RESULTS if run.is_dir() else run


def _number(v: Any) -> bool:
    return v is None or (
        isinstance(v, int | float) and not isinstance(v, bool) and math.isfinite(v)
    )


def row_problem(row: dict[str, Any]) -> str | None:
    """Why a row cannot be graded or shown; None when it fits."""
    for key in ("output", "error", "reason", "status"):
        if row.get(key) is not None and not isinstance(row[key], str):
            return f"{key} is not text"
    checks = row.get("checks", [])
    if checks is not None:
        if not isinstance(checks, list):
            return "checks is not a list"
        for c in checks:
            if not isinstance(c, dict) or not isinstance(c.get("passed"), bool):
                return "a check is not an object with passed true/false"
            if not isinstance(c.get("label", ""), str) or not isinstance(c.get("detail", ""), str):
                return "a check label or detail is not text"
    for key in ("judge", "human"):
        v = row.get(key)
        if v is not None and not isinstance(v, dict):
            return f"{key} is not an object"
        if isinstance(v, dict):
            for sub in ("verdict", "reason", "note"):
                if v.get(sub) is not None and not isinstance(v[sub], str):
                    return f"{key}.{sub} is not text"
            if not _number(v.get("cost_usd")):
                return f"{key}.cost_usd is not a finite number"
    for key in ("latency_ms", "cost_usd", "wall_ms"):
        if not _number(row.get(key)):
            return f"{key} is not a finite number"
    return None


def load_meta(run: Path) -> dict[str, Any]:
    """run.json of a run dir ({} when there is none); a file that is not one is an error."""
    path = results_path(run).parent / "run.json"
    if not path.is_file():
        return {}
    try:
        meta = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, ValueError) as exc:
        raise ResultsError(f"{path.name}: not readable JSON") from exc
    if not isinstance(meta, dict):
        raise ResultsError(f"{path.name}: not a JSON object")
    ids = meta.get("case_ids", [])
    if not isinstance(ids, list) or not all(isinstance(i, str) for i in ids):
        raise ResultsError(f"{path.name}: case_ids is not a list of ids")
    for key in ("run_id", "suite", "provider", "model", "prompt_version", "target"):
        if meta.get(key) is not None and not isinstance(meta[key], str):
            raise ResultsError(f"{path.name}: {key} is not text")
    return meta


def expected_ids(run: Path) -> list[str]:
    """The case ids a run was started with (run.json), [] when unknown."""
    return list(load_meta(run).get("case_ids", []))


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
        problem = row_problem(row)
        if problem:
            raise ResultsError(f"{path.name}:{n}: {problem}")
        rows.append(row)
    ids = [r["case_id"] for r in rows]
    if len(ids) != len(set(ids)):
        raise ResultsError(f"{path.name}: duplicate case_id")
    return rows


def dump_row(row: dict[str, Any]) -> str:
    """One stored line; e-mail addresses masked (`scrub`)."""
    return json.dumps(scrub(row), ensure_ascii=False, sort_keys=True)


def append_row(path: Path, row: dict[str, Any]) -> None:
    with Path(path).open("a", encoding="utf-8") as fh:
        fh.write(dump_row(row) + "\n")


def write_rows(path: Path, rows: list[dict[str, Any]]) -> None:
    """Refresh a results file by overwrite (write a sibling, then os.replace onto it)."""
    path = Path(path)
    tmp = path.with_name(path.name + ".new")
    tmp.write_text("".join(dump_row(r) + "\n" for r in rows), encoding="utf-8")
    os.replace(tmp, path)


RAW_KEYS = ("rules-only", "p50", "p95", "judged")


def _ms(v: float | None) -> str:
    if v is None:
        raise ResultsError("no latency in the rows")
    return f"{v:.0f}" if float(v).is_integer() else f"{v:.1f}"


def _jsonl(path: Path, text: str) -> list[dict[str, Any]]:
    out = []
    for n, line in enumerate(text.splitlines(), 1):
        if not line.strip():
            continue
        try:
            obj = json.loads(line)
        except ValueError as exc:
            raise ResultsError(f"{path.name}:{n}: not JSON") from exc
        if not isinstance(obj, dict):
            raise ResultsError(f"{path.name}:{n}: not a JSON object")
        out.append(obj)
    return out


def raw_value(path: Path, key: str | None = None) -> str:
    """The RESULTS.md value a raw file backs: `passed/expected` of a run (expected = the ids in
    its run.json, so a missing case counts as not passed), `N` of a pytest log's `N passed`
    line, or the code of a saved `gate exit: N` line.

    Also: `agreed/rows` of a calibration.jsonl and the calls used of a calls.jsonl counter
    (call lines - refund lines). `key` on a run: `rules-only` (pass rate with judge and human
    verdicts left out), `p50` / `p95` (latency ms), `judged` (judge pass verdicts / judged rows).
    """
    import re

    path = Path(path)
    if key is not None and key not in RAW_KEYS:
        raise ResultsError(f"unknown key {key!r} (one of {', '.join(RAW_KEYS)})")
    if path.is_dir() or path.name == RESULTS:
        rows = load_rows(path)
        if key == "rules-only":
            rows = [{**r, "judge": None, "human": None} for r in rows]
        t = totals(rows, expected_ids(path))
        if key == "p50":
            return _ms(t.latency_p50_ms)
        if key == "p95":
            return _ms(t.latency_p95_ms)
        if key == "judged":
            judged = [r for r in rows if r.get("judge")]
            if not judged:
                raise ResultsError(f"{path.name}: no judged row")
            ok = sum(1 for r in judged if r["judge"].get("verdict") == "pass")
            return f"{ok}/{len(judged)}"
        return f"{t.passed}/{t.cases}"
    if key is not None:
        raise ResultsError(f"key {key!r} needs a run dir or {RESULTS}")
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise ResultsError(f"cannot read {path.name}: {type(exc).__name__}") from exc
    if path.name == "calibration.jsonl":
        rows = _jsonl(path, text)
        if not rows:
            raise ResultsError(f"{path.name}: no row")
        agreed = sum(
            1
            for r in rows
            if isinstance(r.get("judge"), dict) and r["judge"].get("verdict") == r.get("label")
        )
        return f"{agreed}/{len(rows)}"
    if path.name == "calls.jsonl":
        lines = _jsonl(path, text)
        return str(sum(-1 if r.get("kind") == "refund" else 1 for r in lines))
    m = re.search(r"^(\d+) passed\b", text, re.M) or re.search(r"\b(\d+) passed in ", text)
    if m:
        return m.group(1)
    m = re.search(r"^gate exit: (\d+)$", text, re.M)
    if m:
        return m.group(1)
    raise ResultsError(f"{path.name}: no value found")
