from __future__ import annotations

import json

from conftest import CALIBRATION, SUITE

from agent_eval_harness.cli import main
from agent_eval_harness.providers import scrub
from agent_eval_harness.providers.base import EMAIL, EMAIL_PLACEHOLDER, PLACEHOLDERS

ADDRESS = "jo.tester@example.com"  # invented


def test_scrub_masks_emails_at_any_depth_and_leaves_the_input_alone():
    raw = {
        "result": f"The email on your account ({ADDRESS}) is on file.",
        "session_id": "real-session",
        "deep": [{"text": f"x {ADDRESS}", "n": 3}, [f"<{ADDRESS}>"]],
    }
    out = scrub(raw)
    assert out["result"] == "The email on your account (<email>) is on file."
    assert out["session_id"] == PLACEHOLDERS["session_id"]
    assert out["deep"] == [{"text": "x <email>", "n": 3}, ["<<email>>"]]
    assert ADDRESS in raw["result"] and raw["session_id"] == "real-session"
    assert scrub(f"mail {ADDRESS}") == "mail <email>"
    assert not EMAIL.search(EMAIL_PLACEHOLDER)


def test_an_address_in_a_reply_reaches_no_file(tmp_path):
    scripts = tmp_path / "scripts"
    scripts.mkdir()
    agent = scripts / "agent.yaml"
    agent.write_text(f"default: Please write to {ADDRESS} about it.\nrules: []\n")
    judge = scripts / "judge.yaml"
    reason = f"It names {ADDRESS}."
    verdict = json.dumps({"verdict": "pass", "reason": reason})
    judge.write_text(f"default: {json.dumps(verdict)}\nrules: []\n")  # a JSON string is YAML
    out = tmp_path / "out"
    fake = ["--provider", "fake", "--script", str(agent)]
    fake_judge = ["--judge-provider", "fake", "--judge-script", str(judge)]
    run = ["run", str(SUITE), *fake, *fake_judge, "--prompt-version", "v2", "--out", str(out)]
    assert main([*run, "--run-id", "r", "--record", str(out / "recordings")]) == 0
    assert main(["grade", str(out / "r"), "--suite", str(SUITE), *fake_judge]) == 0
    assert main(["report", str(out / "r"), "--suite", str(SUITE)]) == 0
    assert main(["calibrate", str(CALIBRATION), *fake_judge, "--out", str(out / "cal")]) == 0
    names = {p.relative_to(out).as_posix() for p in out.rglob("*") if p.is_file()}
    assert {"r/results.jsonl", "r/envelopes.jsonl", "r/report.html"} <= names
    assert {"cal/calibration.jsonl", "cal/envelopes.jsonl"} <= names
    assert any(n.startswith("recordings/") for n in names)
    for path in out.rglob("*"):
        if path.is_file():
            text = path.read_text(encoding="utf-8")
            assert ADDRESS not in text and not EMAIL.search(text), path.name
    rows = [json.loads(x) for x in (out / "r" / "results.jsonl").read_text().splitlines()]
    assert rows and all(r["output"] == "Please write to <email> about it." for r in rows)
    assert any((r["judge"] or {}).get("reason") == "It names <email>." for r in rows)
    assert "Please write to &lt;email&gt; about it." in (out / "r" / "report.html").read_text()


def test_scrub_dir_masks_a_planted_address_and_changes_nothing_else(tmp_path, capsys):
    run = tmp_path / "run"
    (run / "recordings").mkdir(parents=True)
    clean = json.dumps({"output": "no address here", "n": 1}, sort_keys=True)
    planted = json.dumps({"output": f"Line one\n{ADDRESS}, é"}, ensure_ascii=False)
    files = {
        "results.jsonl": f"{clean}\n{planted}\n",
        "recordings/a.json": json.dumps({"result": f"é{ADDRESS}"}, indent=2) + "\n",
        "report.html": f"<td>write to {ADDRESS}</td>\n",
        "run.json": json.dumps({"run_id": "r"}) + "\n",
        "notes.txt": "nothing to mask\n",
    }
    for name, text in files.items():
        (run / name).write_text(text, encoding="utf-8")
    (run / "blob.bin").write_bytes(b"\xff\xfe" + ADDRESS.encode())
    before = {p: p.read_bytes() for p in run.rglob("*") if p.is_file()}

    assert main(["scrub", str(run)]) == 0
    assert "3 file(s) changed" in capsys.readouterr().out
    for path, old in before.items():
        new = path.read_bytes()
        if path.suffix == ".bin":  # not UTF-8 text: left as is
            assert new == old
            continue
        mask = "&lt;email&gt;" if path.suffix == ".html" else EMAIL_PLACEHOLDER
        assert new == old.replace(ADDRESS.encode(), mask.encode()), path.name
        if path.suffix == ".jsonl":
            for line_old, line_new in zip(old.splitlines(), new.splitlines(), strict=True):
                assert json.loads(line_new) == scrub(json.loads(line_old))
        elif path.suffix == ".json":
            assert json.loads(new) == scrub(json.loads(old))
    assert main(["scrub", str(run)]) == 0
    assert "0 file(s) changed" in capsys.readouterr().out
