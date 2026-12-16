from __future__ import annotations

import json
import os
import subprocess
import sys

from conftest import AGENT, CALIBRATION, ROOT, SUITE, row, write_run

from agent_eval_harness.cli import main

FAKE = ["--provider", "fake", "--script", str(AGENT / "fake_script.yaml")]


def test_run_then_report_offline(tmp_path, capsys):
    assert (
        main(
            [
                "run",
                str(SUITE),
                *FAKE,
                "--prompt-version",
                "v2",
                "--out",
                str(tmp_path),
                "--run-id",
                "x",
            ]
        )
        == 0
    )
    rows = [json.loads(x) for x in (tmp_path / "x" / "results.jsonl").read_text().splitlines()]
    assert len(rows) == 20 and {r["prompt_version"] for r in rows} == {"v2"}
    assert main(["report", str(tmp_path / "x")]) == 0
    assert (tmp_path / "x" / "report.html").is_file()
    assert "results written to" in capsys.readouterr().out


def test_diff_and_gate_exit_codes(tmp_path):
    base = write_run(tmp_path / "base", [row("a"), row("b")])
    drop = write_run(tmp_path / "drop", [row("a"), row("b", passed=False)])
    short = write_run(tmp_path / "short", [row("a")])
    assert main(["diff", str(base), str(base)]) == 0
    assert main(["gate", str(base), str(base)]) == 0
    assert main(["diff", str(base), str(drop)]) == 1
    assert main(["gate", str(base), str(drop)]) == 1
    assert main(["gate", str(base), str(short)]) == 1
    assert main(["gate", str(base), str(drop), "--max-drop", "0.5"]) == 0


def test_bad_input_is_one_error_line_and_exit_2(tmp_path, capsys):
    (tmp_path / "bad.yaml").write_text("suite: s\ncases: []\n")
    assert main(["run", str(tmp_path / "bad.yaml")]) == 2
    assert main(["gate", str(tmp_path / "nope"), str(tmp_path / "nope")]) == 2
    (tmp_path / "junk").mkdir()
    (tmp_path / "junk" / "results.jsonl").write_text("not json\n")
    assert main(["report", str(tmp_path / "junk")]) == 2
    err = capsys.readouterr().err
    assert err.count("aeh: error:") == 3 and "Traceback" not in err


def test_live_provider_with_zero_budget_makes_no_call(tmp_path, capsys):
    rc = main(
        ["run", str(SUITE), "--provider", "claude-cli", "--out", str(tmp_path), "--run-id", "l"]
    )
    assert rc == 1
    assert "stopped: budget: live-call cap 0 reached" in capsys.readouterr().out
    assert not (tmp_path / "l" / "calls.jsonl").exists()
    assert not (tmp_path / "l" / "results.jsonl").exists()


def test_human_export_import_roundtrip(tmp_path):
    run = write_run(tmp_path / "r", [row("a")])
    assert main(["human", "export", str(run), str(tmp_path / "q.csv")]) == 0
    (tmp_path / "v.csv").write_text("case_id,verdict,note\na,fail,wrong tone\n")
    assert main(["human", "import", str(run), str(tmp_path / "v.csv")]) == 0
    assert json.loads((run / "results.jsonl").read_text())["status"] == "fail"


def test_calibrate_writes_rows_and_agreement(tmp_path, capsys):
    assert (
        main(
            [
                "calibrate",
                str(CALIBRATION),
                "--judge-script",
                str(AGENT / "fake_judge.yaml"),
                "--out",
                str(tmp_path),
            ]
        )
        == 0
    )
    assert len((tmp_path / "calibration.jsonl").read_text().splitlines()) == 12
    assert "judge agreement with labels:" in capsys.readouterr().out


def test_demo_gate_codes_and_committed_report(tmp_path, capsys):
    assert main(["demo", "--out", str(tmp_path), "--root", str(ROOT)]) == 0
    assert "demo gate exit codes: same run 0, quality drop 1" in capsys.readouterr().out
    committed = (ROOT / "docs" / "report-demo.html").read_bytes()
    assert (tmp_path / "report.html").read_bytes() == committed


def test_demo_rerun_refreshes_the_same_dir(tmp_path):
    for _ in range(2):
        assert main(["demo", "--out", str(tmp_path), "--root", str(ROOT)]) == 0
    assert len((tmp_path / "demo-v2" / "results.jsonl").read_text().splitlines()) == 20


def test_report_is_the_same_under_different_hash_seeds(tmp_path):
    outs = []
    for seed in ("1", "2", "3"):
        out = tmp_path / seed
        env = {**os.environ, "PYTHONHASHSEED": seed}
        subprocess.run(
            [
                sys.executable,
                "-m",
                "agent_eval_harness",
                "demo",
                "--out",
                str(out),
                "--root",
                str(ROOT),
            ],
            env=env,
            check=True,
            capture_output=True,
        )
        outs.append((out / "report.html").read_bytes())
    assert outs[0] == outs[1] == outs[2]
