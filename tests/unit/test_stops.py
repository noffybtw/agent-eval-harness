"""The live-call cap and a dead provider stop a command with exit 1 and spoil no paid work."""

from __future__ import annotations

import json
import multiprocessing
import subprocess
import tempfile
from collections import Counter
from pathlib import Path

import pytest
from conftest import CALIBRATION, CAPTURED, SUITE

import agent_eval_harness.providers as P
from agent_eval_harness.cli import main
from agent_eval_harness.graders.judge import JUDGE_SYSTEM
from agent_eval_harness.providers import BudgetExceeded, CallBudget
from agent_eval_harness.providers.claude_cli import ClaudeCliProvider

SUCCESS = json.loads((CAPTURED / "claude-cli-success.synthetic.json").read_text())
AUTH = (CAPTURED / "claude-cli-error-auth.synthetic.json").read_text()
IDS = [ln.split("id:")[1].strip() for ln in SUITE.read_text().splitlines() if "- id:" in ln]
VERDICT = '{"verdict": "pass", "score": 1, "reason": "ok"}'


class FakeCli:
    """Stands in for subprocess.run. plan(n) -> 'ok' | 'bad' | 'auth' | 'missing'."""

    def __init__(self, plan, session="cccccccc-dddd-4eee-8fff-abcdefabcdef"):
        self.plan = plan
        self.n = 0
        self.session = session

    def __call__(self, argv, **kw):
        self.n += 1
        self.argv = argv
        what = self.plan(self.n)
        if what == "missing":
            raise FileNotFoundError(2, "No such file or directory", "claude")
        if what == "bad":
            return subprocess.CompletedProcess(argv, 1, "error: unknown option\n", "")
        if what == "auth":
            return subprocess.CompletedProcess(argv, 1, AUTH, "")
        env = dict(SUCCESS, session_id=self.session, uuid=self.session[::-1])
        env["result"] = VERDICT if JUDGE_SYSTEM in argv else "Returns are accepted within 30 days."
        return subprocess.CompletedProcess(argv, 0, json.dumps(env), "")


@pytest.fixture
def cli(monkeypatch):
    """Install a FakeCli behind `--provider claude-cli`; returns a setter."""

    def install(plan, **kw):
        fake = FakeCli(plan, **kw)

        class Patched(ClaudeCliProvider):
            def __init__(self, budget, model="claude-sonnet-5-5", **_):
                super().__init__(
                    budget,
                    model=model,
                    runner=fake,
                    workdir_factory=lambda: tempfile.mkdtemp(prefix="claude-cli-"),
                )

        monkeypatch.setattr(P, "ClaudeCliProvider", Patched)
        return fake

    return install


def rows(run: Path) -> list[dict]:
    p = run / "results.jsonl"
    return [json.loads(x) for x in p.read_text().splitlines() if x.strip()] if p.is_file() else []


def calls(L: Path) -> int:
    return CallBudget(L / "calls.jsonl", 0).used()


def live(L: Path, cap: int = 60) -> list[str]:
    return ["--calls", str(L / "calls.jsonl"), "--budget", str(cap), "--record", str(L / "rec")]


def run_v(L: Path, v: str, *more: str) -> int:
    return main(
        ["run", str(SUITE), "--provider", "claude-cli", "--prompt-version", v,
         "--run-id", f"live-{v}", "--out", str(L), *more]
    )  # fmt: skip


def grade(L: Path, *more: str) -> int:
    return main(
        ["grade", str(L / "live-v2"), "--suite", str(SUITE), "--judge-provider", "claude-cli",
         *more]
    )  # fmt: skip


# M1: the cap inside grade / calibrate


def test_cap_during_grade_stops_with_exit_1_and_keeps_rows_unjudged(tmp_path, cli):
    cli(lambda n: "ok")
    assert run_v(tmp_path, "v2", *live(tmp_path, 20)) == 0
    before = {r["case_id"]: r for r in rows(tmp_path / "live-v2")}
    assert grade(tmp_path, *live(tmp_path, 23)) == 1  # 3 judge calls left for 20 rows
    after = rows(tmp_path / "live-v2")
    verdicts = Counter((r["judge"] or {}).get("verdict") for r in after)
    assert verdicts == {"pass": 3, None: 17}
    assert "error" not in {r["status"] for r in after}
    for r in after[3:]:
        assert r == before[r["case_id"]]  # an unjudged row stays as it was


def test_grade_again_keeps_paid_verdicts_and_judges_only_the_rest(tmp_path, cli):
    fake = cli(lambda n: "ok")
    run_v(tmp_path, "v2", *live(tmp_path, 20))
    only = ["--only", ",".join(IDS[:4])]
    assert grade(tmp_path, *only, *live(tmp_path, 24)) == 0
    first = {r["case_id"]: r["judge"] for r in rows(tmp_path / "live-v2")}
    starts = fake.n
    assert grade(tmp_path, *only, *live(tmp_path, 24)) == 0  # at the cap: nothing to judge
    assert fake.n == starts and calls(tmp_path) == 24
    again = {r["case_id"]: r["judge"] for r in rows(tmp_path / "live-v2")}
    assert again == first and all(again[i]["verdict"] == "pass" for i in IDS[:4])


def test_calibrate_at_the_cap_keeps_earlier_verdicts_and_exits_1(tmp_path, cli):
    cli(lambda n: "ok")
    out = tmp_path / "cal"
    args = ["calibrate", str(CALIBRATION), "--judge-provider", "claude-cli", "--out", str(out)]
    assert main([*args, *live(tmp_path, 5)]) == 1
    first = [json.loads(x) for x in (out / "calibration.jsonl").read_text().splitlines()]
    assert len(first) == 5 and {r["judge"]["verdict"] for r in first} == {"pass"}
    assert main([*args, *live(tmp_path, 5)]) == 1  # repeated at the cap: nothing overwritten
    again = [json.loads(x) for x in (out / "calibration.jsonl").read_text().splitlines()]
    assert again == first
    assert main([*args, *live(tmp_path, 12)]) == 0  # 7 more calls finish the set
    assert len((out / "calibration.jsonl").read_text().splitlines()) == 12 and calls(tmp_path) == 12
    kinds = [json.loads(x)["kind"] for x in (out / "envelopes.jsonl").read_text().splitlines()]
    assert kinds == ["judge"] * 12  # m3: calibration envelopes are stored too


# M2: a dead CLI costs a few calls, and its rows can be re-run


def test_error_envelope_stops_the_run_with_exit_1_and_no_error_row(tmp_path, cli, capsys):
    cli(lambda n: "ok" if n <= 5 else "auth")
    assert run_v(tmp_path, "v1", *live(tmp_path)) == 1
    assert calls(tmp_path) == 6 and len(rows(tmp_path / "live-v1")) == 5
    assert "error envelope" in capsys.readouterr().out
    env = (tmp_path / "live-v1" / "envelopes.jsonl").read_text().splitlines()
    assert json.loads(env[-1])["envelope"]["is_error"] is True  # the stopping envelope is kept
    cli(lambda n: "ok")  # logged in again
    assert run_v(tmp_path, "v1", "--resume", *live(tmp_path)) == 0
    assert len(rows(tmp_path / "live-v1")) == 20 and calls(tmp_path) == 21


def test_missing_binary_stops_at_once_and_is_not_counted(tmp_path, cli):
    fake = cli(lambda n: "missing")
    assert run_v(tmp_path, "v1", *live(tmp_path)) == 1
    assert fake.n == 1 and calls(tmp_path) == 0 and rows(tmp_path / "live-v1") == []


def test_three_provider_errors_in_a_row_stop_the_run(tmp_path, cli):
    fake = cli(lambda n: "bad")
    assert run_v(tmp_path, "v1", *live(tmp_path)) == 1
    assert fake.n == 6 and calls(tmp_path) == 6  # 3 cases x (call + retry), then stop
    assert [r["status"] for r in rows(tmp_path / "live-v1")] == ["error", "error"]


def test_retry_errors_reruns_error_rows_under_the_same_run_id(tmp_path, cli):
    cli(lambda n: "bad" if n in (2, 3) else "ok")  # case 2: call + retry not JSON
    assert run_v(tmp_path, "v1", *live(tmp_path)) == 0
    first = {r["case_id"]: r for r in rows(tmp_path / "live-v1")}
    assert [i for i, r in first.items() if r["status"] == "error"] == [IDS[1]]
    assert run_v(tmp_path, "v1", "--resume", *live(tmp_path)) == 0  # resume keeps it
    assert rows(tmp_path / "live-v1")[1]["status"] == "error"
    cli(lambda n: "ok")
    assert run_v(tmp_path, "v1", "--retry-errors", *live(tmp_path)) == 0
    again = {r["case_id"]: r for r in rows(tmp_path / "live-v1")}
    assert list(again) == IDS and not again[IDS[1]]["error"]
    assert all(again[i] == first[i] for i in IDS if i != IDS[1])  # done rows stay
    assert calls(tmp_path) == 22


def test_preflight_is_one_counted_call_and_exit_0_only_on_success(tmp_path, cli, capsys):
    pf = ["preflight", "--provider", "claude-cli", "--budget-file", str(tmp_path / "c.jsonl")]
    fake = cli(lambda n: "ok")
    assert main([*pf, "--budget", "60"]) == 0
    assert fake.n == 1 and CallBudget(tmp_path / "c.jsonl", 0).used() == 1
    assert "--system-prompt" in fake.argv  # the first live use of that flag
    cli(lambda n: "bad")  # not JSON: no retry in preflight
    assert main([*pf, "--budget", "60"]) == 1
    assert CallBudget(tmp_path / "c.jsonl", 0).used() == 2
    cli(lambda n: "auth")
    assert main([*pf, "--budget", "60"]) == 1
    cli(lambda n: "missing")
    assert main([*pf, "--budget", "60"]) == 1
    assert CallBudget(tmp_path / "c.jsonl", 0).used() == 3
    cli(lambda n: "ok")
    assert main([*pf, "--budget", "3"]) == 1  # at the cap: refused, nothing started
    assert "FAIL" in capsys.readouterr().out


# M3: --only names known ids; the v1/v2 gate can compare rules-only rows


def test_only_with_an_unknown_id_exits_2_naming_it(tmp_path, cli, capsys):
    cli(lambda n: "ok")
    run_v(tmp_path, "v2", *live(tmp_path, 20))
    assert grade(tmp_path, "--only", f"{IDS[0]},retrun-window", *live(tmp_path)) == 2
    assert "retrun-window" in capsys.readouterr().err and calls(tmp_path) == 20


def test_gate_rules_only_ignores_judge_verdicts(tmp_path, cli):
    cli(lambda n: "ok")
    run_v(tmp_path, "v1", *live(tmp_path, 20))
    run_v(tmp_path, "v2", *live(tmp_path, 40))
    v2 = tmp_path / "live-v2" / "results.jsonl"
    judged = [{**r, "judge": {"verdict": "fail", "reason": "no", "prompt_version": "judge-v1"}}
              for r in rows(tmp_path / "live-v2")]  # fmt: skip
    v2.write_text("".join(json.dumps(r) + "\n" for r in judged))
    base = ["gate", str(tmp_path / "live-v1"), str(tmp_path / "live-v2"), "--suite", str(SUITE)]
    assert main(base) == 1
    assert main([*base, "--rules-only"]) == 0


# M5: one counter file, several processes


def _hammer(path, cap, q):
    b = CallBudget(Path(path), cap)
    n = 0
    try:
        while True:
            b.spend("call")
            n += 1
    except BudgetExceeded:
        q.put(n)


def test_two_processes_on_one_counter_file_never_pass_the_cap(tmp_path):
    for rnd in range(4):
        path = tmp_path / f"r{rnd}" / "calls.jsonl"
        q = multiprocessing.get_context("fork").Queue()
        ps = [
            multiprocessing.get_context("fork").Process(target=_hammer, args=(str(path), 60, q))
            for _ in range(4)
        ]
        for p in ps:
            p.start()
        for p in ps:
            p.join()
        assert len(path.read_text().splitlines()) == 60
        assert sum(q.get() for _ in ps) == 60


# m1: the case timeout covers a call and its retry


def test_case_timeout_shorter_than_two_provider_timeouts_is_rejected(tmp_path, cli, capsys):
    fake = cli(lambda n: "ok")
    assert run_v(tmp_path, "v1", "--timeout", "120", *live(tmp_path)) == 2
    assert "--timeout" in capsys.readouterr().err and fake.n == 0
    assert run_v(tmp_path, "v1", *live(tmp_path, 1)) == 1  # the default (400 s) is accepted


# m2: --resume cannot mix prompt versions


def test_resume_with_another_prompt_version_is_refused(tmp_path, cli, capsys):
    cli(lambda n: "ok")
    base = ["run", str(SUITE), "--provider", "claude-cli", "--run-id", "live-v1",
            "--out", str(tmp_path)]  # fmt: skip
    assert main([*base, "--prompt-version", "v1", *live(tmp_path, 5)]) == 1
    meta = (tmp_path / "live-v1" / "run.json").read_text()
    assert main([*base, "--prompt-version", "v2", "--resume", *live(tmp_path)]) == 2
    assert "prompt_version 'v1'" in capsys.readouterr().err
    assert (tmp_path / "live-v1" / "run.json").read_text() == meta
    assert {r["prompt_version"] for r in rows(tmp_path / "live-v1")} == {"v1"}


# m13: session ids never reach disk


def test_session_id_and_uuid_values_never_reach_disk(tmp_path, cli):
    secret = "deadbeef-cafe-4abc-8def-feedfacebead"
    cli(lambda n: "ok", session=secret)
    run_v(tmp_path, "v2", *live(tmp_path, 22), "--judge-provider", "claude-cli")
    main(["calibrate", str(CALIBRATION), "--judge-provider", "claude-cli",
          "--out", str(tmp_path / "cal"), *live(tmp_path, 23)])  # fmt: skip
    blob = "".join(p.read_text() for p in tmp_path.rglob("*") if p.is_file())
    assert secret not in blob and secret[::-1] not in blob
    recs = list((tmp_path / "rec").glob("*.json"))
    assert recs
    for rec in recs:
        data = json.loads(rec.read_text())
        assert data["envelope"]["session_id"] == P.base.PLACEHOLDERS["session_id"]
        assert {"ts", "model"} <= set(data)  # m3: ts and requested model in each recording
