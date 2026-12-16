from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).parent.parent
CAPTURED = Path(__file__).parent / "fixtures" / "captured"
DOCS = Path(__file__).parent / "fixtures" / "docs"
BAD = Path(__file__).parent / "bad_samples"
SUITE = ROOT / "evals" / "support.yaml"
CALIBRATION = ROOT / "evals" / "judge_calibration.yaml"
AGENT = ROOT / "examples" / "support_agent"


def load_captured(name: str) -> dict:
    return json.loads((CAPTURED / name).read_text())


def row(case_id: str, passed: bool = True, **extra: Any) -> dict[str, Any]:
    """A minimal result row: one rule check that passed or failed."""
    out = {
        "case_id": case_id,
        "output": "answer",
        "error": None,
        "checks": [{"kind": "contains", "label": "contains: x", "passed": passed, "detail": ""}],
        "judge": None,
        "human": None,
        "latency_ms": 10,
        "cost_usd": 0.001,
    }
    out.update(extra)
    return out


def write_run(run_dir: Path, rows: list[dict[str, Any]], case_ids: list[str] | None = None) -> Path:
    run_dir.mkdir(parents=True, exist_ok=True)
    (run_dir / "results.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
    if case_ids is not None:
        (run_dir / "run.json").write_text(
            json.dumps({"run_id": run_dir.name, "case_ids": case_ids})
        )
    return run_dir


@pytest.fixture
def clock():
    t = [1_000.0]

    def now() -> float:
        t[0] += 1.0
        return t[0]

    return now
