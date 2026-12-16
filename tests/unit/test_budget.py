from __future__ import annotations

import json

import pytest

from agent_eval_harness.providers import BudgetExceeded, CallBudget


def test_counts_persist_and_cap_holds(tmp_path, clock):
    path = tmp_path / "run" / "calls.jsonl"
    assert CallBudget(path, 2, clock).spend("call") == 1
    assert CallBudget(path, 2, clock).spend("retry") == 2
    with pytest.raises(BudgetExceeded):
        CallBudget(path, 2, clock).spend("call")
    rows = [json.loads(x) for x in path.read_text().splitlines()]
    assert [r["n"] for r in rows] == [1, 2]
    assert rows[0]["ts"] < rows[1]["ts"]
