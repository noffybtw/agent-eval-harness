"""Single-file HTML report of one run (optionally against a baseline). No JavaScript, no external
resources, no file paths: the same results always give the same bytes."""

from __future__ import annotations

from importlib import resources
from pathlib import Path
from typing import Any

import jinja2

from .diff import RunDiff, diff_runs
from .results import load_meta, load_rows, restatus, results_path, row_cost, totals


def _meta(run: Path, rows: list[dict[str, Any]]) -> dict[str, Any]:
    meta: dict[str, Any] = dict(load_meta(run))
    first = rows[0] if rows else {}
    for key in ("run_id", "suite", "provider", "model", "prompt_version", "target"):
        if meta.get(key) is None:
            v = first.get(key)
            meta[key] = v if isinstance(v, str) else None
    meta.setdefault("judge_prompt_version", None)
    meta["run_id"] = meta.get("run_id") or results_path(run).parent.name
    return meta


def _ms(value: Any) -> str:
    return "-" if value is None else f"{float(value):.0f}"


def _cost(row: dict[str, Any]) -> str:
    c = row_cost(row)
    return "-" if c is None else f"{c:.6f}"


def render_report(
    run: Path, baseline: Path | None = None, suite_ids: list[str] | None = None
) -> str:
    rows = [restatus(dict(r)) for r in load_rows(run)]
    meta = _meta(run, rows)
    expected = list(dict.fromkeys([*meta.get("case_ids", []), *(suite_ids or [])]))
    diff: RunDiff | None = diff_runs(baseline, run, suite_ids) if baseline is not None else None
    env = jinja2.Environment(
        autoescape=True, undefined=jinja2.StrictUndefined, keep_trailing_newline=True
    )
    source = (
        resources.files(__package__)
        .joinpath("templates/report.html.j2")
        .read_text(encoding="utf-8")
    )
    baseline_id = None
    if baseline is not None:
        baseline_id = _meta(baseline, load_rows(baseline))["run_id"]
    return env.from_string(source).render(
        meta=meta,
        t=totals(rows, expected),
        rows=rows,
        diff=diff,
        baseline_id=baseline_id,
        ms=_ms,
        cost=_cost,
    )


def write_report(
    run: Path, out: Path, baseline: Path | None = None, suite_ids: list[str] | None = None
) -> Path:
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(render_report(run, baseline, suite_ids), encoding="utf-8")
    return out
