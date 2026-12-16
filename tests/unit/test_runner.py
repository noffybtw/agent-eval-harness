from __future__ import annotations

import json
import threading
import uuid

import pytest
from conftest import SUITE

from agent_eval_harness.cases import Suite, load_suite
from agent_eval_harness.diff import diff_runs
from agent_eval_harness.gate import gate
from agent_eval_harness.providers import BudgetExceeded, FakeProvider
from agent_eval_harness.results import load_rows
from agent_eval_harness.runner import RunError, grade_run, run_suite
from agent_eval_harness.targets import PythonTarget

RELEASE = threading.Event()


def module(tmp_path, body):
    """Write a target module with a unique name; return its ref."""
    name = "tgt_" + uuid.uuid4().hex[:8]
    (tmp_path / f"{name}.py").write_text(body)
    return f"{name}:answer"


def suite(*ids, checks=None):
    return Suite.model_validate(
        {
            "suite": "t",
            "judge": {"rubric": "be right"},
            "cases": [{"id": i, "input": f"question {i}", "checks": checks or []} for i in ids],
        }
    )


def ticker():
    n = [0]

    def now():
        n[0] += 1
        return f"2026-12-16T00:00:{n[0]:02d}Z"

    return now


def run(tmp_path, s, ref, factory=FakeProvider, **kw):
    target = PythonTarget(ref, tmp_path, ".", {})
    kw.setdefault("clock", ticker())
    return run_suite(
        s,
        target,
        factory,
        tmp_path / "run",
        run_id="r",
        provider_name="fake",
        model="fake-model",
        **kw,
    )


ECHO = "def answer(text, provider):\n    return provider.complete(text)\n"


def test_one_row_per_case_in_suite_order(tmp_path):
    s = suite("a", "b", "c", checks=[{"contains": "ok"}])
    summary = run(tmp_path, s, module(tmp_path, ECHO))
    rows = load_rows(tmp_path / "run")
    assert [r["case_id"] for r in rows] == ["a", "b", "c"]
    assert summary.ran == 3 and not summary.stopped
    assert all(r["status"] == "pass" and r["output"] == "ok" for r in rows)
    meta = json.loads((tmp_path / "run" / "run.json").read_text())
    assert meta["case_ids"] == ["a", "b", "c"]


def test_every_stored_envelope_has_ts_model_and_project_next_to_it(tmp_path):
    run(tmp_path, suite("a", "b"), module(tmp_path, ECHO))
    logged = [
        json.loads(x) for x in (tmp_path / "run" / "envelopes.jsonl").read_text().splitlines()
    ]
    assert len(logged) == 2
    for entry in logged:
        assert entry["ts"].startswith("2026-12-16T") and entry["model"] == "fake-model"
        assert entry["project"] == "t" and entry["envelope"]["type"] == "result"
        assert "ts" not in entry["envelope"]


def test_fresh_provider_per_case(tmp_path):
    made = []

    def factory():
        made.append(FakeProvider())
        return made[-1]

    run(tmp_path, suite("a", "b", "c"), module(tmp_path, ECHO), factory)
    assert len(made) == 3 and all(len(p.prompts) == 1 for p in made)


def test_existing_results_need_resume_and_resume_skips_done_cases(tmp_path):
    ref = module(tmp_path, ECHO)
    run(tmp_path, suite("a"), ref)
    with pytest.raises(RunError, match="--resume"):
        run(tmp_path, suite("a", "b"), ref)
    summary = run(tmp_path, suite("a", "b"), ref, resume=True)
    assert (summary.ran, summary.skipped) == (1, 1)
    assert [r["case_id"] for r in load_rows(tmp_path / "run")] == ["a", "b"]


def test_runner_timeout_marks_the_case_and_goes_on(tmp_path):
    body = (
        "from test_runner import RELEASE\n"
        "def answer(text, provider):\n"
        "    if 'slow' in text:\n"
        "        RELEASE.wait(30)\n"
        "    return 'ok'\n"
    )
    RELEASE.clear()
    try:
        run(tmp_path, suite("fast", "slow", "after"), module(tmp_path, body), timeout_s=0.2)
    finally:
        RELEASE.set()
    rows = {r["case_id"]: r for r in load_rows(tmp_path / "run")}
    assert rows["slow"]["error"] == "timeout" and rows["slow"]["status"] == "error"
    assert rows["fast"]["status"] == rows["after"]["status"] == "pass"


def test_target_exception_is_an_error_row_not_a_crash(tmp_path):
    body = "def answer(text, provider):\n    raise KeyError('boom')\n"
    run(tmp_path, suite("a"), module(tmp_path, body))
    (r,) = load_rows(tmp_path / "run")
    assert r["status"] == "error" and r["error"].startswith("KeyError")


def test_budget_stop_leaves_cases_missing_so_the_gate_fails(tmp_path):
    class Capped(FakeProvider):
        calls = 0

        def complete(self, prompt, system=None):
            Capped.calls += 1
            if Capped.calls > 1:
                raise BudgetExceeded("live-call cap 1 reached")
            return super().complete(prompt, system)

    s = suite("a", "b", "c")
    summary = run(tmp_path, s, module(tmp_path, ECHO), Capped)
    assert summary.stopped and summary.ran == 1
    d = diff_runs(tmp_path / "run", tmp_path / "run", suite_ids=s.ids())
    assert d.missing == ["b", "c"] and not gate(d).ok


def test_inline_judge_and_judge_envelopes(tmp_path):
    judge = FakeProvider(default='{"verdict": "fail", "reason": "wrong"}')
    run(tmp_path, suite("a"), module(tmp_path, ECHO), judge_provider=judge)
    (r,) = load_rows(tmp_path / "run")
    assert r["judge"]["verdict"] == "fail" and r["status"] == "fail"
    kinds = [
        json.loads(x)["kind"]
        for x in (tmp_path / "run" / "envelopes.jsonl").read_text().splitlines()
    ]
    assert kinds == ["target", "judge"]


def test_grade_run_regrades_rules_and_judges_only_selected(tmp_path):
    run(tmp_path, suite("a", "b"), module(tmp_path, ECHO))
    stricter = suite("a", "b", checks=[{"contains": "not in the answer"}])
    rows = grade_run(
        tmp_path / "run", stricter, FakeProvider(default='{"verdict": "pass"}'), only={"a"}
    )
    assert [r["status"] for r in rows] == ["fail", "fail"]
    assert rows[0]["judge"]["verdict"] == "pass" and rows[1]["judge"] is None


def test_toy_agent_answers_through_the_python_target():
    s = load_suite(SUITE)
    target = PythonTarget(s.target.ref, SUITE.parent, s.target.path, {"prompt_version": "v2"})
    script = SUITE.parent.parent / "examples" / "support_agent" / "fake_script.yaml"
    res = target.run(s.cases[0].input, lambda: FakeProvider.from_script(script), 10)
    assert res.error is None and "30 days" in res.text
    assert res.completion is not None and res.latency_ms == res.completion.duration_ms
