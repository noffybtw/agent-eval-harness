"""Property tests: graders never raise on arbitrary text and never invent a pass."""

from __future__ import annotations

import json

from hypothesis import given, settings
from hypothesis import strategies as st

from agent_eval_harness.cases import Check
from agent_eval_harness.graders.judge import parse_verdict
from agent_eval_harness.graders.rules import grade_rules
from agent_eval_harness.results import final_status

CHECKS = [
    Check.model_validate(c)
    for c in (
        {"contains": "30 days"},
        {"forbid": "guarantee"},
        {"regex": r"(?i)\b\d+ business days\b"},
        {"max_lines": 3},
        {
            "json_schema": {
                "type": "object",
                "required": ["a"],
                "properties": {"a": {"type": "array", "items": {"type": "integer"}}},
            }
        },
    )
]

json_values = st.recursive(
    st.none() | st.booleans() | st.integers() | st.floats(allow_nan=False) | st.text(max_size=20),
    lambda inner: (
        st.lists(inner, max_size=4) | st.dictionaries(st.text(max_size=5), inner, max_size=4)
    ),
    max_leaves=12,
)


@settings(max_examples=200, deadline=None)
@given(st.text())
def test_rule_graders_never_raise_on_any_text(text):
    results = grade_rules(text, CHECKS)
    assert len(results) == len(CHECKS) and all(isinstance(r.passed, bool) for r in results)


@settings(max_examples=200, deadline=None)
@given(json_values)
def test_json_schema_grader_never_raises_on_any_json(value):
    (r,) = grade_rules(json.dumps(value), [CHECKS[-1]])
    assert isinstance(r.passed, bool)


@settings(max_examples=300, deadline=None)
@given(st.text())
def test_judge_parser_never_raises_and_passes_only_an_explicit_pass(text):
    v = parse_verdict(text)
    assert v.verdict in ("pass", "fail", "error")
    if v.verdict == "pass":
        body = text.strip()
        if body.startswith("```"):
            body = body.split("\n", 1)[1].rsplit("\n", 1)[0]
        assert json.loads(body)["verdict"] == "pass"


@settings(max_examples=200, deadline=None)
@given(json_values)
def test_judge_parser_on_any_json_value(value):
    v = parse_verdict(json.dumps(value))
    if v.verdict == "pass":
        assert isinstance(value, dict) and value["verdict"] == "pass"
    assert final_status({"checks": [], "judge": v.to_dict()})[0] == (
        "pass" if v.verdict == "pass" else "fail" if v.verdict == "fail" else "error"
    )
