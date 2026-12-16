"""Compare a candidate run with a baseline, case by case, over the expected case ids.

Expected ids = baseline ids, plus the suite's ids and the ids the candidate's run.json says it
should have run. A case missing from the candidate counts as not passed, so dropping a failing
case can never raise the pass rate.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .results import Totals, expected_ids, final_status, load_rows, totals

MISSING = "missing"


@dataclass(frozen=True)
class CaseChange:
    case_id: str
    baseline: str
    candidate: str


@dataclass(frozen=True)
class RunDiff:
    expected: list[str]
    baseline: Totals
    candidate: Totals
    changes: list[CaseChange] = field(default_factory=list)
    missing: list[str] = field(default_factory=list)
    extra: list[str] = field(default_factory=list)

    @property
    def regressions(self) -> list[CaseChange]:
        return [c for c in self.changes if c.baseline == "pass" and c.candidate != "pass"]

    @property
    def fixes(self) -> list[CaseChange]:
        return [c for c in self.changes if c.baseline != "pass" and c.candidate == "pass"]

    def pass_rate(self, which: str) -> float:
        t = self.baseline if which == "baseline" else self.candidate
        return t.passed / len(self.expected) if self.expected else 0.0


def declared_ids(run: Path) -> list[str]:
    return expected_ids(run)


def rules_only(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The rows as graded by rules alone (judge and human verdicts left out)."""
    return [{**r, "judge": None, "human": None} for r in rows]


def diff_rows(
    base_rows: list[dict[str, Any]],
    cand_rows: list[dict[str, Any]],
    extra_expected: list[str] | None = None,
) -> RunDiff:
    base = {r["case_id"]: r for r in base_rows}
    cand = {r["case_id"]: r for r in cand_rows}
    expected = list(base)
    for cid in extra_expected or []:
        if cid not in base and cid not in expected:
            expected.append(cid)
    changes = []
    for cid in expected:
        b = final_status(base[cid])[0] if cid in base else MISSING
        c = final_status(cand[cid])[0] if cid in cand else MISSING
        if b != c:
            changes.append(CaseChange(cid, b, c))
    missing = [cid for cid in expected if cid not in cand]
    extra = [cid for cid in cand if cid not in expected]
    return RunDiff(
        expected=expected,
        baseline=totals([base[c] for c in expected if c in base]),
        candidate=totals([cand[c] for c in expected if c in cand]),
        changes=changes,
        missing=missing,
        extra=extra,
    )


def diff_runs(
    baseline: Path,
    candidate: Path,
    suite_ids: list[str] | None = None,
    rules: bool = False,
) -> RunDiff:
    """rules=True: both runs graded by rules only (a judged run against a rules-only one)."""
    extra = list(suite_ids or []) + declared_ids(candidate)
    base, cand = load_rows(baseline), load_rows(candidate)
    if rules:
        base, cand = rules_only(base), rules_only(cand)
    return diff_rows(base, cand, extra)


def _fmt_rate(d: RunDiff, which: str) -> str:
    t = d.baseline if which == "baseline" else d.candidate
    return f"{t.passed}/{len(d.expected)} ({d.pass_rate(which):.1%})"


def render_text(d: RunDiff) -> str:
    lines = [
        f"expected cases: {len(d.expected)}",
        f"baseline pass:  {_fmt_rate(d, 'baseline')}",
        f"candidate pass: {_fmt_rate(d, 'candidate')}",
        f"cost USD:       {d.baseline.cost_usd:.6f} -> {d.candidate.cost_usd:.6f}",
        f"latency p50 ms: {d.baseline.latency_p50_ms} -> {d.candidate.latency_p50_ms}",
        f"latency p95 ms: {d.baseline.latency_p95_ms} -> {d.candidate.latency_p95_ms}",
    ]
    for label, items in (("regressed", d.regressions), ("fixed", d.fixes)):
        for c in items:
            lines.append(f"{label}: {c.case_id} {c.baseline} -> {c.candidate}")
    for cid in d.missing:
        lines.append(f"missing in candidate: {cid}")
    for cid in d.extra:
        lines.append(f"not expected (ignored): {cid}")
    if not d.changes and not d.missing:
        lines.append("no change per case")
    return "\n".join(lines)
