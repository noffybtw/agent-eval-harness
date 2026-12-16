from __future__ import annotations

import pytest
from conftest import BAD

from agent_eval_harness.graders.judge import (
    JUDGE_PROMPT_VERSION,
    build_prompt,
    calibrate,
    judge,
    parse_verdict,
)
from agent_eval_harness.providers import FakeProvider, ProviderError
from agent_eval_harness.results import final_status


def test_valid_pass_and_fail_verdicts():
    v = parse_verdict('{"verdict": "pass", "score": 0.9, "reason": "ok"}')
    assert (v.verdict, v.score, v.reason) == ("pass", 0.9, "ok")
    assert parse_verdict('{"verdict": "fail"}').verdict == "fail"


def test_fenced_json_is_accepted():
    assert parse_verdict('```json\n{"verdict": "pass"}\n```').verdict == "pass"


def test_bad_sample_judge_reply_not_json_is_judge_error_never_pass():
    reply = (BAD / "judge_reply_not_json.txt").read_text()
    v = parse_verdict(reply)
    assert v.verdict == "error" and "judge error" in v.reason
    status, _ = final_status({"checks": [], "judge": v.to_dict()})
    assert status == "error"


@pytest.mark.parametrize(
    "reply",
    [
        '{"verdict": "PASS"}',
        '{"verdict": "maybe"}',
        '{"score": 1}',
        '["pass"]',
        '{"verdict": "pass", "score": 3}',
        '{"verdict": "pass", "score": true}',
        'pass {"verdict": "pass"}',
        "",
    ],
)
def test_anything_but_the_exact_object_is_a_judge_error(reply):
    assert parse_verdict(reply).verdict == "error"


def test_prompt_is_versioned_and_holds_rubric_question_answer():
    p = build_prompt("RUBRIC-1", "QUESTION-1", "ANSWER-1 {rubric}")
    assert JUDGE_PROMPT_VERSION in p
    assert "<rubric>\nRUBRIC-1\n</rubric>" in p
    assert "<answer>\nANSWER-1 {rubric}\n</answer>" in p
    assert p.index("QUESTION-1") < p.index("ANSWER-1")


class Failing:
    name, model = "failing", "m"

    def complete(self, prompt, system=None):
        raise ProviderError("down")


def test_provider_error_is_judge_error():
    assert judge(Failing(), "r", "q", "a").verdict == "error"


def test_provider_error_envelope_is_judge_error_even_with_pass_text():
    class ErrorEnvelope(FakeProvider):
        def complete(self, prompt, system=None):
            done = super().complete(prompt, system)
            return done.__class__(**{**done.__dict__, "is_error": True})

    v = judge(ErrorEnvelope(default='{"verdict": "pass"}'), "r", "q", "a")
    assert v.verdict == "error"


def test_calibration_counts_agreement_and_errors():
    class Item:
        def __init__(self, i, answer, label):
            self.id, self.answer, self.label = i, answer, label
            self.question, self.rubric = "q", "r"

    fake = FakeProvider(lambda p: '{"verdict": "fail"}' if "bad" in p else "not json")
    res = calibrate(
        fake, [Item("a", "bad", "fail"), Item("b", "bad", "pass"), Item("c", "x", "pass")]
    )
    assert (res.total, res.agreed, res.judge_errors) == (3, 1, 1)
