"""End-to-end agent loop tests with a scripted model - no API, no tokens."""

import json

from kavel import agent
from kavel.harness import HarnessConfig
from kavel.trace import TraceRecorder, Usage, read_trace
from tests.helpers import ScriptedAdapter, call, done_call, turn


def run(tmp_path, turns, cfg=None, cheap=None, verifier=None, usage=None):
    rec = TraceRecorder(tmp_path / "trace.jsonl", run_id="t", model="scripted", task="toy")
    model = ScriptedAdapter(turns, usage=usage)
    result = agent.run_task(
        "Create out.txt containing exactly 'hello from kavel'.",
        str(tmp_path), model, cfg or HarnessConfig(), rec,
        cheap_model=cheap, verifier=verifier,
    )
    return result, read_trace(tmp_path / "trace.jsonl")


def test_solves_toy_task_with_full_trace(tmp_path):
    turns = [
        turn("creating it", call("bash", command="printf 'hello from kavel\\n' > out.txt")),
        turn("done", done_call("created out.txt", "cat out.txt", "hello from kavel")),
    ]
    result, events = run(tmp_path, turns, verifier=lambda: (tmp_path / "out.txt").read_text().strip() == "hello from kavel")
    assert result.outcome == "pass" and result.done_accepted
    kinds = [e["ev"] for e in events]
    assert kinds[0] == "meta" and kinds[-1] == "final"
    assert "recon" in kinds and "llm" in kinds and "tool" in kinds and "evidence" in kinds
    ev = next(e for e in events if e["ev"] == "evidence")
    assert ev["reproduced"] is True
    fin = events[-1]
    assert fin["outcome"] == "pass" and fin["tokens_total"] > 0 and fin["tool_calls"] == 1


def test_fabricated_evidence_is_rejected_then_fixed(tmp_path):
    turns = [
        turn("claiming early", done_call("did it", "cat out.txt", "hello from kavel")),
        turn("oops, actually doing it", call("bash", command="printf 'hello from kavel\\n' > out.txt")),
        turn("done", done_call("created for real", "cat out.txt", "hello from kavel")),
    ]
    result, events = run(tmp_path, turns)
    assert result.done_accepted
    evs = [e for e in events if e["ev"] == "evidence"]
    assert [e["reproduced"] for e in evs] == [False, True]


def test_governor_hard_stop_marks_unsolved(tmp_path):
    cfg = HarnessConfig()
    cfg.budget.max_tokens_per_task = 1000
    turns = [turn("wandering", call("bash", command=f"echo {i}")) for i in range(10)]
    result, events = run(tmp_path, turns, cfg=cfg, usage=Usage(input_fresh=150, output=50))
    assert result.outcome == "fail"
    tiers = [e["tier"] for e in events if e["ev"] == "governor"]
    assert "halftime" in tiers and "wrapup" in tiers and tiers[-1] == "exhausted"


def test_checker_not_done_feeds_back_once(tmp_path):
    checker_says = [
        turn("NOT_DONE: out.txt missing trailing content"),
        turn("DONE"),
    ]
    turns = [
        turn("create", call("bash", command="printf 'hello from kavel\\n' > out.txt")),
        turn("done", done_call("created", "cat out.txt", "hello from kavel")),
        turn("done again", done_call("verified again", "cat out.txt", "hello from kavel")),
    ]
    result, events = run(tmp_path, turns, cheap=ScriptedAdapter(checker_says))
    assert result.done_accepted
    verdicts = [e["verdict"] for e in events if e["ev"] == "checker"]
    assert verdicts == ["NOT_DONE", "DONE"]


def test_retry_guard_blocks_in_loop(tmp_path):
    turns = [
        turn("try", call("bash", command="exit 3")),
        turn("retry same", call("bash", command="exit 3")),
        turn("give up", done_call("done", "true", "")),
        turn("ok", call("bash", command="printf 'hello from kavel\\n' > out.txt")),
        turn("done", done_call("done", "cat out.txt", "hello from kavel")),
    ]
    result, events = run(tmp_path, turns)
    mids = [e for e in events if e["ev"] == "middleware" and e["kind"] == "retry_guard"]
    assert len(mids) == 1 and "blocked exact retry" in mids[0]["detail"]


def test_compaction_resets_context_and_writes_state(tmp_path):
    cfg = HarnessConfig()
    cfg.compaction.trigger_context_tokens = 300
    # The cheap model serves both the compactor and the checker, in order:
    # distill JSON first, then the checker verdict.
    distiller = ScriptedAdapter([
        turn(json.dumps({"facts": "out.txt needed", "files_touched": "none",
                         "done": "explored", "next": "create out.txt", "open_errors": "none"})),
        turn("DONE"),
    ])
    big = "x" * 4000
    turns = [
        turn("explore", call("bash", command=f"echo {big}")),
        turn("create", call("bash", command="printf 'hello from kavel\\n' > out.txt")),
        turn("done", done_call("created", "cat out.txt", "hello from kavel")),
    ]
    result, events = run(tmp_path, turns, cfg=cfg, cheap=distiller)
    assert any(e["ev"] == "compaction" for e in events)
    assert (tmp_path / "STATE.md").exists()
    assert "out.txt" in (tmp_path / "STATE.md").read_text()


def test_ablation_flags_disable_mechanisms(tmp_path):
    cfg = HarnessConfig(flags={"recon": False, "diet": False, "dedupe": False,
                               "retry_guard": False, "checker": False})
    turns = [
        turn("a", call("bash", command="exit 5")),
        turn("retry allowed", call("bash", command="exit 5")),
        turn("fix", call("bash", command="printf 'hello from kavel\\n' > out.txt")),
        turn("done", done_call("ok", "cat out.txt", "hello from kavel")),
    ]
    result, events = run(tmp_path, turns, cfg=cfg)
    assert result.done_accepted
    assert not any(e["ev"] == "recon" for e in events)
    assert not any(e["ev"] == "middleware" and e["kind"] == "retry_guard" for e in events)


def test_string_evidence_is_rejected_not_crashed(tmp_path):
    """DeepSeek in the wild sent verification_evidence as a bare string -
    the harness must feed back the schema error, not raise."""
    turns = [
        turn("create", call("bash", command="printf 'hello from kavel\\n' > out.txt")),
        turn("done badly", call("done", summary="did it",
                                verification_evidence="pytest passed")),
        turn("done properly", done_call("did it right", "cat out.txt", "hello from kavel")),
    ]
    result, events = run(tmp_path, turns)
    assert result.done_accepted
    evs = [e for e in events if e["ev"] == "evidence"]
    assert [e["reproduced"] for e in evs] == [False, True]


def test_non_dict_tool_arguments_feedback(tmp_path):
    turns = [
        turn("bad call", {"id": "x1", "name": "bash", "arguments": "ls -la"}),
        turn("ok", call("bash", command="printf 'hello from kavel\\n' > out.txt")),
        turn("done", done_call("ok", "cat out.txt", "hello from kavel")),
    ]
    result, events = run(tmp_path, turns)
    assert result.done_accepted


def test_done_reject_death_loop_aborts(tmp_path):
    """31 consecutive malformed done calls burned a real run's whole budget;
    the loop must abort after MAX_DONE_REJECTS and let the verifier judge."""
    turns = [turn("work", call("bash", command="printf 'hello from kavel\\n' > out.txt"))]
    turns += [
        turn(f"bad done {i}", call("done", summary="done", verification_evidence={}))
        for i in range(10)
    ]
    result, events = run(
        tmp_path, turns,
        verifier=lambda: (tmp_path / "out.txt").exists(),
    )
    assert result.outcome == "pass"          # filesystem was actually correct
    assert not result.done_accepted          # but done was never accepted
    aborts = [e for e in events if e["ev"] == "middleware" and e["kind"] == "done_loop_abort"]
    assert len(aborts) == 1
    evs = [e for e in events if e["ev"] == "evidence"]
    assert len(evs) <= 7                     # not 31


def test_checker_not_done_never_false_succeeds_without_verifier(tmp_path):
    """Regression: a NOT_DONE checker must not turn into acceptance just because
    retries ran out. With no external verifier (i.e. `kavel run`), that produced
    false successes."""
    checker_always_no = ScriptedAdapter([turn(f"NOT_DONE: not really done {i}") for i in range(12)])
    turns = [turn("create", call("bash", command="printf 'x' > out.txt"))]
    turns += [turn(f"claim {i}", done_call("done", "cat out.txt", "x")) for i in range(8)]
    result, events = run(tmp_path, turns, cheap=checker_always_no)  # verifier=None
    assert not result.done_accepted  # checker never approved -> no false success
    assert result.outcome == "fail"


def test_exec_verified_completion_bypasses_checker(tmp_path):
    """A test command exiting 0 is objective proof - the subjective LLM
    checker must be skipped (fixes the go/counter false-NOT_DONE cap-hit)."""
    class ExplodingChecker:
        model = "boom"
        def complete(self, messages, tools):
            raise AssertionError("checker must be bypassed for execution-verified done")
    turns = [
        turn("write a passing test", call("bash",
             command="printf 'import unittest\\nclass T(unittest.TestCase):\\n    def test_ok(self): self.assertTrue(True)\\n' > t_x_test.py")),
        turn("done", done_call("tests pass", "python3 -m unittest t_x_test", "OK")),
    ]
    result, events = run(tmp_path, turns, cheap=ExplodingChecker())
    assert result.done_accepted
    ch = [e for e in events if e["ev"] == "checker"]
    assert ch and "skipped" in ch[0]["reason"]
