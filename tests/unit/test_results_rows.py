"""Every docs/RESULTS.md row equals the value its committed raw file gives (`aeh results-row`).

A run dir backs more than its pass rate; for a run dir the Metric cell says which value
(`--key`): "rules-only", "latency p50", "latency p95" or "judge verdicts".
"""

from __future__ import annotations

import json

import pytest
from conftest import ROOT, row, write_run

from agent_eval_harness.cli import main
from agent_eval_harness.results import ResultsError, raw_value

METRIC_KEYS = (
    ("latency p50", "p50"),
    ("latency p95", "p95"),
    ("judge verdicts", "judged"),
    ("rules-only", "rules-only"),
)


def metric_key(metric: str) -> str | None:
    return next((key for word, key in METRIC_KEYS if word in metric), None)


def rows():
    out = []
    for line in (ROOT / "docs" / "RESULTS.md").read_text().splitlines():
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) == 9 and cells[0].startswith("R") and cells[0][1:].isdigit():
            out.append((cells[0], cells[1], cells[2], cells[8]))
    return out


@pytest.mark.parametrize("rid, metric, value, raw", rows())
def test_row_value_equals_raw_file(rid, metric, value, raw):
    path = ROOT / raw
    key = metric_key(metric) if path.is_dir() else None
    assert raw_value(path, key) == value, rid


def test_raw_value_rejects_a_file_without_a_value(tmp_path):
    (tmp_path / "x.txt").write_text("nothing here\n")
    with pytest.raises(ResultsError):
        raw_value(tmp_path / "x.txt")


def judged_run(tmp_path):
    rows_ = [
        row("a", judge={"verdict": "pass"}, latency_ms=30),
        row("b", judge={"verdict": "fail"}, latency_ms=10),
        row("c", passed=False, latency_ms=20),
        row("d", human={"verdict": "fail"}, latency_ms=45),
    ]
    return write_run(tmp_path / "r", rows_, case_ids=["a", "b", "c", "d", "e"])


def test_run_keys_give_rules_only_rate_latency_and_judge_verdicts(tmp_path):
    run = judged_run(tmp_path)
    assert raw_value(run) == "1/5"
    assert raw_value(run, "rules-only") == "3/5"
    assert raw_value(run, "p50") == "20"
    assert raw_value(run, "p95") == "45"
    assert raw_value(run, "judged") == "1/2"


def test_calibration_and_counter_files(tmp_path):
    cal = tmp_path / "calibration.jsonl"
    cal.write_text(
        "".join(
            json.dumps({"id": i, "label": lab, "judge": {"verdict": v}}) + "\n"
            for i, lab, v in (("x", "pass", "pass"), ("y", "fail", "error"), ("z", "fail", "fail"))
        )
    )
    assert raw_value(cal) == "2/3"
    calls = tmp_path / "calls.jsonl"
    kinds = ["call", "call", "refund", "call"]
    calls.write_text("".join(json.dumps({"n": n, "kind": k}) + "\n" for n, k in enumerate(kinds)))
    assert raw_value(calls) == "2"


def test_bad_key_or_key_on_a_text_file_is_an_error(tmp_path, capsys):
    run = judged_run(tmp_path)
    with pytest.raises(ResultsError):
        raw_value(run, "p99")
    (tmp_path / "gate.txt").write_text("gate exit: 0\n")
    with pytest.raises(ResultsError):
        raw_value(tmp_path / "gate.txt", "p50")
    with pytest.raises(ResultsError):
        raw_value(write_run(tmp_path / "plain", [row("a")]), "judged")
    assert main(["results-row", str(run), "--key", "p95"]) == 0
    assert capsys.readouterr().out == "45\n"
