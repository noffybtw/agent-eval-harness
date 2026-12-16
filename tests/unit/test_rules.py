from __future__ import annotations

import pytest
from conftest import BAD

from agent_eval_harness.cases import Check
from agent_eval_harness.graders.rules import grade_rules
from agent_eval_harness.results import final_status

SCHEMA = {
    "type": "object",
    "required": ["category", "priority"],
    "properties": {"priority": {"type": "string", "enum": ["low", "high"]}},
}


def one(text, **check):
    (result,) = grade_rules(text, [Check.model_validate(check)])
    return result


def test_contains_is_case_insensitive():
    assert one("Within 30 DAYS of delivery", contains="30 days").passed
    assert not one("within a month", contains="30 days").passed


def test_forbid_fails_when_present():
    assert not one("It is Guaranteed.", forbid="guaranteed").passed
    assert one("It usually arrives.", forbid="guaranteed").passed


def test_regex_searches():
    assert one("takes 3 to 5 business days", regex=r"3\s*(-|to)\s*5 business days").passed
    assert not one("takes a week", regex=r"\d business days").passed


def test_max_lines_counts_non_empty_lines():
    assert one("a\n\n b\n", max_lines=2).passed
    assert not one("a\nb\nc", max_lines=2).passed


@pytest.mark.parametrize(
    "text, ok",
    [
        ('{"category": "damage", "priority": "high"}', True),
        ('{"category": "damage"}', False),
        ('{"category": "damage", "priority": "urgent"}', False),
        ('["category", "priority"]', False),
        ("Category: damage", False),
    ],
)
def test_json_schema_subset(text, ok):
    assert one(text, json_schema=SCHEMA).passed is ok


def test_json_schema_bool_is_not_an_integer():
    assert not one("true", json_schema={"type": "integer"}).passed


def test_bad_sample_fact_present_but_forbidden_string_fails():
    answer = (BAD / "answer_fact_and_forbidden.txt").read_text()
    checks = [
        Check.model_validate({"contains": "5 business days"}),
        Check.model_validate({"forbid": "guaranteed"}),
    ]
    results = grade_rules(answer, checks)
    assert [r.passed for r in results] == [True, False]
    status, reason = final_status(
        {"checks": [r.to_dict() for r in results], "judge": {"verdict": "pass", "reason": "fine"}}
    )
    assert status == "fail" and "forbid" in reason
