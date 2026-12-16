from __future__ import annotations

import pytest
from conftest import CALIBRATION, SUITE

from agent_eval_harness.cases import CaseFileError, Check, load_calibration, load_suite


def write(tmp_path, text):
    p = tmp_path / "suite.yaml"
    p.write_text(text)
    return p


BASE = "suite: s\ncases:\n"


def test_support_suite_has_twenty_unique_cases_with_checks():
    suite = load_suite(SUITE)
    assert len(suite.cases) == 20
    assert len(set(suite.ids())) == 20
    assert all(c.checks for c in suite.cases)
    assert suite.target is not None and suite.target.kind == "python"
    assert suite.judge is not None


def test_calibration_has_twelve_labelled_answers_both_labels():
    cal = load_calibration(CALIBRATION)
    assert len(cal.items) == 12
    labels = [i.label for i in cal.items]
    assert labels.count("pass") == 6 and labels.count("fail") == 6


def test_check_shorthand_becomes_kind_and_value():
    c = Check.model_validate({"contains": "30 days"})
    assert (c.kind, c.value) == ("contains", "30 days")


@pytest.mark.parametrize(
    "case_text, fragment",
    [
        ("  - id: a\n    input: x\n  - id: a\n    input: y\n", "duplicate case id"),
        ("  - id: a\n    input: x\n    checks:\n      - regex: '('\n", "regex does not compile"),
        ("  - id: a\n    input: x\n    checks:\n      - sounds_good: yes\n", "kind"),
        ("  - id: a\n    input: ''\n", "input"),
        ("  - id: a\n    input: x\n    checks:\n      - max_lines: 0\n", "max_lines"),
        (
            "  - id: a\n    input: x\n    checks:\n      - json_schema: {type: thing}\n",
            "unknown type",
        ),
        ("  - id: Bad Id\n    input: x\n", "id"),
        ("  - id: a\n    input: x\n    surprise: 1\n", "surprise"),
    ],
)
def test_invalid_case_files_are_rejected_with_a_reason(tmp_path, case_text, fragment):
    with pytest.raises(CaseFileError) as exc:
        load_suite(write(tmp_path, BASE + case_text))
    assert fragment in str(exc.value)


def test_not_yaml_and_missing_file_are_case_file_errors(tmp_path):
    with pytest.raises(CaseFileError, match="not valid YAML"):
        load_suite(write(tmp_path, "suite: [unclosed"))
    with pytest.raises(CaseFileError, match="cannot read"):
        load_suite(tmp_path / "nope.yaml")


def test_case_rubric_overrides_suite_rubric():
    suite = load_suite(SUITE)
    by_id = {c.id: c for c in suite.cases}
    assert suite.rubric_for(by_id["shipping-standard"]) != suite.judge.rubric
    assert suite.rubric_for(by_id["return-window"]) == suite.judge.rubric
