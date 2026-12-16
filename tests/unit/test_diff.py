from __future__ import annotations

from conftest import row, write_run

from agent_eval_harness.diff import diff_rows, diff_runs, render_text


def test_equal_runs_have_no_change():
    rows = [row("a"), row("b", passed=False)]
    d = diff_rows(rows, rows)
    assert d.changes == [] and d.missing == [] and d.regressions == []
    assert "no change per case" in render_text(d)


def test_regression_and_fix_are_listed():
    d = diff_rows([row("a"), row("b", passed=False)], [row("a", passed=False), row("b")])
    assert [c.case_id for c in d.regressions] == ["a"]
    assert [c.case_id for c in d.fixes] == ["b"]


def test_swapped_statuses_keep_the_pass_rate_but_show_both_changes():
    d = diff_rows([row("a"), row("b", passed=False)], [row("a", passed=False), row("b")])
    assert d.pass_rate("baseline") == d.pass_rate("candidate") == 0.5
    text = render_text(d)
    assert "regressed: a pass -> fail" in text and "fixed: b fail -> pass" in text


def test_missing_counts_as_not_passed_and_extra_is_ignored():
    d = diff_rows([row("a"), row("b")], [row("a"), row("z")])
    assert d.missing == ["b"] and d.extra == ["z"]
    assert d.pass_rate("candidate") == 0.5
    assert d.regressions[0].candidate == "missing"


def test_suite_and_declared_ids_extend_the_expected_set(tmp_path):
    base = write_run(tmp_path / "base", [row("a")])
    cand = write_run(tmp_path / "cand", [row("a")], case_ids=["a", "never-ran"])
    d = diff_runs(base, cand, suite_ids=["a", "from-suite"])
    assert d.expected == ["a", "from-suite", "never-ran"]
    assert d.missing == ["from-suite", "never-ran"]
