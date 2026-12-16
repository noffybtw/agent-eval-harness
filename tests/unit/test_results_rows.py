"""Every docs/RESULTS.md row equals the value its committed raw file gives (`aeh results-row`)."""

from __future__ import annotations

import pytest
from conftest import ROOT

from agent_eval_harness.results import ResultsError, raw_value


def rows():
    out = []
    for line in (ROOT / "docs" / "RESULTS.md").read_text().splitlines():
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) == 9 and cells[0].startswith("R") and cells[0][1:].isdigit():
            out.append((cells[0], cells[2], cells[8]))
    return out


@pytest.mark.parametrize("rid, value, raw", rows())
def test_row_value_equals_raw_file(rid, value, raw):
    assert raw_value(ROOT / raw) == value, rid


def test_raw_value_rejects_a_file_without_a_value(tmp_path):
    (tmp_path / "x.txt").write_text("nothing here\n")
    with pytest.raises(ResultsError):
        raw_value(tmp_path / "x.txt")
