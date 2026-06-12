"""Regenerate the golden recording in tests/golden/.

Runs the scripted toy trajectory through the RecordingAdapter so the
committed recording matches the current harness exactly. Run after any
deliberate change to prompts/tools, then commit the updated files:

    .venv/bin/python -m tests.make_golden
"""

from __future__ import annotations

import shutil
import tempfile
from pathlib import Path

from kavel import agent
from kavel.adapters.replay import RecordingAdapter
from kavel.harness import HarnessConfig
from kavel.trace import TraceRecorder
from tests.helpers import ScriptedAdapter, call, done_call, turn

GOLDEN_DIR = Path(__file__).parent / "golden"

TOY_TASK = "Create a file named out.txt containing exactly the line 'hello from kavel'."
TOY_SCRIPT = [
    turn("Checking the workspace first.", call("bash", _id="c1", command="ls -la")),
    turn("Creating the artifact.", call("bash", _id="c2", command="printf 'hello from kavel\\n' > out.txt")),
    turn("Done.", done_call("Created out.txt with the required content.", "cat out.txt", "hello from kavel")),
]


def main() -> None:
    GOLDEN_DIR.mkdir(exist_ok=True)
    calls_path = GOLDEN_DIR / "toy.calls.jsonl"
    trace_path = GOLDEN_DIR / "toy.trace.jsonl"
    calls_path.unlink(missing_ok=True)
    trace_path.unlink(missing_ok=True)

    workdir = tempfile.mkdtemp(prefix="kavel_golden_")
    try:
        model = RecordingAdapter(ScriptedAdapter([dict(t) for t in TOY_SCRIPT]), calls_path)
        rec = TraceRecorder(trace_path, run_id="golden_toy", model="scripted", task=TOY_TASK)
        result = agent.run_task(TOY_TASK, workdir, model, HarnessConfig(), rec)
        assert result.done_accepted, "golden trajectory must complete"
        print(f"recorded {calls_path} and {trace_path} (outcome={result.outcome})")
    finally:
        shutil.rmtree(workdir, ignore_errors=True)


if __name__ == "__main__":
    main()
