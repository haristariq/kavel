"""The golden regression test (§3.4): replay the committed recording
offline and assert on trace events - the harness's behavior, pinned."""

from pathlib import Path

import pytest

from kavel import agent
from kavel.adapters.replay import ReplayAdapter
from kavel.harness import HarnessConfig
from kavel.trace import TraceRecorder, read_trace
from tests.make_golden import TOY_TASK

GOLDEN = Path(__file__).parent / "golden" / "toy.calls.jsonl"


@pytest.mark.skipif(not GOLDEN.exists(), reason="run tests/make_golden.py first")
def test_golden_toy_replays_offline(tmp_path):
    rec = TraceRecorder(tmp_path / "replay.jsonl", run_id="replay", model="replay", task=TOY_TASK)
    result = agent.run_task(TOY_TASK, str(tmp_path), ReplayAdapter(GOLDEN), HarnessConfig(), rec)

    assert result.done_accepted
    assert (tmp_path / "out.txt").read_text().strip() == "hello from kavel"

    events = read_trace(tmp_path / "replay.jsonl")
    kinds = [e["ev"] for e in events]
    assert kinds[0] == "meta" and kinds[-1] == "final"
    assert "recon" in kinds, "recon digest must run before the first model call"
    tools = [e for e in events if e["ev"] == "tool"]
    assert [t["name"] for t in tools] == ["bash", "bash"]
    ev = next(e for e in events if e["ev"] == "evidence")
    assert ev["reproduced"] is True
    assert events[-1]["outcome"] == "pass"
