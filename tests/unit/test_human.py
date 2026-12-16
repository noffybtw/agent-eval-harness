from __future__ import annotations

import csv

import pytest
from conftest import row, write_run

from agent_eval_harness.graders.human import (
    COLUMNS,
    HumanQueueError,
    export_queue,
    import_verdicts,
)
from agent_eval_harness.results import load_rows


def test_export_writes_one_line_per_case_with_empty_verdicts(tmp_path):
    run = write_run(tmp_path / "r", [row("a"), row("b", needs_human=True)])
    assert export_queue(run, tmp_path / "q.csv") == 2
    recs = list(csv.DictReader((tmp_path / "q.csv").open()))
    assert tuple(recs[0]) == COLUMNS
    assert [r["case_id"] for r in recs] == ["a", "b"] and all(r["verdict"] == "" for r in recs)
    assert export_queue(run, tmp_path / "f.csv", only_flagged=True) == 1


@pytest.mark.parametrize("prefix", ["=", "+", "-", "@", "\t", "\r"])
def test_formula_like_cells_are_quoted_on_export(tmp_path, prefix):
    run = write_run(tmp_path / "r", [row("a", output=prefix + "HYPERLINK(1)")])
    export_queue(run, tmp_path / "q.csv")
    (rec,) = csv.DictReader((tmp_path / "q.csv").open(newline=""))
    assert rec["output"] == "'" + prefix + "HYPERLINK(1)"


def test_import_sets_human_verdict_and_restatuses(tmp_path):
    run = write_run(tmp_path / "r", [row("a"), row("b")])
    export_queue(run, tmp_path / "q.csv")
    text = (tmp_path / "q.csv").read_text().splitlines()
    assert text[1].endswith(",,")
    text[1] = text[1][:-2] + ",fail,too vague"
    (tmp_path / "q.csv").write_text("\n".join(text) + "\n")
    assert import_verdicts(run, tmp_path / "q.csv") == 1
    rows = {r["case_id"]: r for r in load_rows(run)}
    assert rows["a"]["human"] == {"verdict": "fail", "note": "too vague"}
    assert rows["a"]["status"] == "fail" and rows["b"]["human"] is None


@pytest.mark.parametrize(
    "body, fragment",
    [
        ("case_id,verdict\nzzz,pass\n", "not in the run"),
        ("case_id,verdict\na,maybe\n", "not pass, fail or empty"),
        ("case_id,verdict\na,pass\na,fail\n", "twice"),
        ("id,decision\na,pass\n", "needs case_id and verdict"),
    ],
)
def test_bad_verdict_files_are_rejected(tmp_path, body, fragment):
    run = write_run(tmp_path / "r", [row("a")])
    (tmp_path / "v.csv").write_text(body)
    with pytest.raises(HumanQueueError, match=fragment):
        import_verdicts(run, tmp_path / "v.csv")
