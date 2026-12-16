from __future__ import annotations

import pytest
from conftest import load_captured

from agent_eval_harness.providers import FakeProvider, Recorder, ReplayMiss, ReplayProvider
from agent_eval_harness.providers.replay import recording_key, save_recording


def test_hit_returns_recorded_answer(tmp_path):
    raw = load_captured("claude-cli-success.synthetic.json")
    save_recording(tmp_path, "claude-sonnet-5-5", None, "ping", raw)
    assert ReplayProvider(tmp_path, "claude-sonnet-5-5").complete("ping").text == "pong"


def test_miss_fails_loudly(tmp_path):
    with pytest.raises(ReplayMiss):
        ReplayProvider(tmp_path, "claude-sonnet-5-5").complete("never recorded")


def test_key_depends_on_model_system_and_prompt():
    base = recording_key("m", None, "p")
    assert base != recording_key("m2", None, "p")
    assert base != recording_key("m", "s", "p")
    assert base != recording_key("m", None, "p2")


def test_recorder_then_replay_gives_the_same_answer(tmp_path):
    live = Recorder(FakeProvider(default="recorded answer", model="m"), tmp_path)
    first = live.complete("q", system="sys")
    again = ReplayProvider(tmp_path, "m").complete("q", system="sys")
    assert again.text == first.text == "recorded answer"
    with pytest.raises(ReplayMiss):
        ReplayProvider(tmp_path, "m").complete("q", system="other system")
