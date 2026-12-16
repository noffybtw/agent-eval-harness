from __future__ import annotations

from conftest import row

from agent_eval_harness.results import final_status, percentile, totals


def test_target_error_beats_everything():
    assert final_status(row("a", error="timeout", human={"verdict": "pass"}))[0] == "error"


def test_failed_rule_beats_judge_and_human_pass():
    r = row("a", passed=False, judge={"verdict": "pass"}, human={"verdict": "pass"})
    assert final_status(r)[0] == "fail"


def test_human_verdict_overrides_judge():
    assert final_status(row("a", judge={"verdict": "fail"}, human={"verdict": "pass"}))[0] == "pass"
    assert final_status(row("a", judge={"verdict": "pass"}, human={"verdict": "fail"}))[0] == "fail"


def test_judge_error_is_error_not_pass():
    assert final_status(row("a", judge={"verdict": "error", "reason": "judge error: x"})) == (
        "error",
        "judge error: x",
    )


def test_percentile_nearest_rank():
    assert percentile([], 50) is None
    assert percentile([5], 95) == 5
    values = list(range(1, 21))
    assert percentile(values, 50) == 10
    assert percentile(values, 95) == 19


def test_totals_add_target_and_judge_cost_and_count_unknown():
    rows = [
        row("a", cost_usd=0.25, judge={"verdict": "pass", "cost_usd": 0.5}),
        row("b", passed=False, cost_usd=None),
        row("c", error="boom", cost_usd=0.125),
    ]
    t = totals(rows)
    assert (t.cases, t.passed, t.failed, t.errors) == (3, 1, 1, 1)
    assert t.cost_usd == 0.875 and t.cost_unknown == 1
