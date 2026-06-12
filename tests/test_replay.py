import pytest

from kavel.adapters.replay import RecordingAdapter, ReplayAdapter, ReplayExhausted
from tests.helpers import ScriptedAdapter, turn


def test_record_then_replay_roundtrip(tmp_path):
    rec_path = tmp_path / "calls.jsonl"
    scripted = ScriptedAdapter([turn("first"), turn("second")])
    recorder = RecordingAdapter(scripted, rec_path)
    msgs = [{"role": "user", "content": "hi"}]
    m1, u1, _ = recorder.complete(msgs, [])
    m2, u2, _ = recorder.complete(msgs + [m1], [])
    assert m1["content"] == "first" and m2["content"] == "second"

    replay = ReplayAdapter(rec_path)
    r1, ru1, _ = replay.complete(msgs, [])
    r2, ru2, _ = replay.complete(msgs + [m1], [])
    assert (r1, r2) == (m1, m2)
    assert vars(ru1) == vars(u1)
    with pytest.raises(ReplayExhausted):
        replay.complete(msgs, [])


def test_replay_sequential_fallback_survives_prompt_drift(tmp_path):
    rec_path = tmp_path / "calls.jsonl"
    recorder = RecordingAdapter(ScriptedAdapter([turn("a"), turn("b")]), rec_path)
    recorder.complete([{"role": "user", "content": "original"}], [])
    recorder.complete([{"role": "user", "content": "original2"}], [])

    replay = ReplayAdapter(rec_path)  # non-strict
    m, _, _ = replay.complete([{"role": "user", "content": "REWORDED"}], [])
    assert m["content"] == "a"

    strict = ReplayAdapter(rec_path, strict=True)
    with pytest.raises(ReplayExhausted):
        strict.complete([{"role": "user", "content": "REWORDED"}], [])
