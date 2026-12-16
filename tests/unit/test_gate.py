from __future__ import annotations

from conftest import BAD, row

from agent_eval_harness.diff import diff_rows, diff_runs
from agent_eval_harness.gate import gate
from agent_eval_harness.results import load_rows, totals


def test_equal_runs_pass():
    rows = [row("a"), row("b", passed=False)]
    assert gate(diff_rows(rows, rows)).exit_code == 0


def test_quality_drop_fails():
    g = gate(diff_rows([row("a"), row("b")], [row("a"), row("b", passed=False)]))
    assert g.exit_code == 1 and "pass rate dropped" in g.reasons[0]


def test_max_drop_tolerates_a_small_drop():
    base = [row(c) for c in "abcd"]
    cand = [row("a", passed=False)] + [row(c) for c in "bcd"]
    assert gate(diff_rows(base, cand), max_drop=0.25).ok
    assert not gate(diff_rows(base, cand), max_drop=0.2).ok


def test_min_pass_rate_floor():
    rows = [row("a"), row("b", passed=False)]
    assert not gate(diff_rows(rows, rows), min_pass_rate=0.75).ok
    assert gate(diff_rows(rows, rows), min_pass_rate=0.5).ok


def test_no_regressions_flag_catches_a_swap_with_equal_pass_rate():
    d = diff_rows([row("a"), row("b", passed=False)], [row("a", passed=False), row("b")])
    assert gate(d).ok
    assert not gate(d, no_regressions=True).ok


def test_errors_count_as_not_passed():
    d = diff_rows([row("a")], [row("a", error="timeout")])
    assert not gate(d).ok


def test_bad_sample_missing_case_fails_gate_instead_of_raising_pass_rate():
    base = BAD / "gate_missing_case" / "baseline.jsonl"
    cand = BAD / "gate_missing_case" / "candidate.jsonl"
    # over its own rows the candidate looks better: 2/2 against 2/3
    assert totals(load_rows(cand)).pass_rate > totals(load_rows(base)).pass_rate
    d = diff_runs(base, cand)
    g = gate(d)
    assert g.exit_code == 1
    assert d.missing == ["c"]
    assert any("missing" in r for r in g.reasons)
    assert d.pass_rate("candidate") <= d.pass_rate("baseline")
