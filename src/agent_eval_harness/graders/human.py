"""Human review queue: export rows to CSV, import the reviewer's verdicts back.

Export columns: case_id, status, reason, input, output, verdict, note. The reviewer fills
`verdict` (pass, fail or empty) and `note`. Cells that a spreadsheet would run as a formula are
prefixed with a quote on export.
"""

from __future__ import annotations

import csv
import io
from pathlib import Path
from typing import Any

from ..results import RESULTS, load_rows, restatus, write_rows

COLUMNS = ("case_id", "status", "reason", "input", "output", "verdict", "note")
_FORMULA = ("=", "+", "-", "@", "\t", "\r")


class HumanQueueError(ValueError):
    """The verdict file does not fit the run."""


def _safe(value: Any) -> str:
    text = "" if value is None else str(value)
    return "'" + text if text.startswith(_FORMULA) else text


def export_queue(run_dir: Path, out: Path, only_flagged: bool = False) -> int:
    rows = load_rows(run_dir)
    picked = [
        r
        for r in rows
        if not only_flagged
        or r.get("needs_human")
        or r.get("status") == "error"
        or (r.get("judge") or {}).get("verdict") == "error"
    ]
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=COLUMNS, lineterminator="\n")
    writer.writeheader()
    for r in picked:
        human = r.get("human") or {}
        writer.writerow(
            {
                "case_id": _safe(r["case_id"]),
                "status": r.get("status", ""),
                "reason": _safe(r.get("reason")),
                "input": _safe(r.get("input")),
                "output": _safe(r.get("output")),
                "verdict": human.get("verdict", ""),
                "note": _safe(human.get("note")),
            }
        )
    Path(out).write_text(buf.getvalue(), encoding="utf-8")
    return len(picked)


def read_verdicts(path: Path) -> dict[str, dict[str, str]]:
    try:
        text = Path(path).read_text(encoding="utf-8-sig")
    except (OSError, UnicodeDecodeError) as exc:
        raise HumanQueueError(f"cannot read {Path(path).name}: {type(exc).__name__}") from exc
    reader = csv.DictReader(io.StringIO(text))
    if not reader.fieldnames or not {"case_id", "verdict"} <= set(reader.fieldnames):
        raise HumanQueueError("verdict file needs case_id and verdict columns")
    out: dict[str, dict[str, str]] = {}
    for n, rec in enumerate(reader, 2):
        cid = (rec.get("case_id") or "").strip()
        verdict = (rec.get("verdict") or "").strip().lower()
        if verdict not in ("", "pass", "fail"):
            raise HumanQueueError(f"line {n}: verdict {verdict[:20]!r} is not pass, fail or empty")
        if cid in out:
            raise HumanQueueError(f"line {n}: case {cid!r} twice")
        if verdict:
            out[cid] = {"verdict": verdict, "note": (rec.get("note") or "").strip()}
    return out


def import_verdicts(run_dir: Path, path: Path) -> int:
    verdicts = read_verdicts(path)
    rows = load_rows(run_dir)
    known = {r["case_id"] for r in rows}
    unknown = sorted(set(verdicts) - known)
    if unknown:
        raise HumanQueueError("verdicts for cases not in the run: " + ", ".join(unknown[:5]))
    for r in rows:
        if r["case_id"] in verdicts:
            r["human"] = verdicts[r["case_id"]]
            restatus(r)
    write_rows(Path(run_dir) / RESULTS, rows)
    return len(verdicts)
