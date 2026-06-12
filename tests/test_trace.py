
from kavel.trace import Pricing, TraceRecorder, Usage, aggregate, read_trace


def test_cache_aware_pricing():
    p = Pricing(input_per_mtok=1.0, output_per_mtok=2.0, cache_read_mult=0.1, cache_write_mult=1.25)
    u = Usage(input_fresh=1_000_000, input_cache_read=1_000_000, input_cache_write=1_000_000, output=1_000_000)
    assert p.cost(u) == 1.0 + 0.1 + 1.25 + 2.0


def test_recorder_accumulates_and_finalizes(tmp_path):
    path = tmp_path / "t.jsonl"
    rec = TraceRecorder(path, run_id="r1", model="scripted", task="toy", pricing=Pricing(1.0, 2.0))
    rec.llm(1, Usage(100, 400, 0, 50), 10)
    rec.tool(1, "bash", "abc", 5000, 1000, dieted=True, dedupe_hit=False, exit_code=0)
    fin = rec.final("pass")
    assert fin["tokens_total"] == 550
    assert fin["tool_calls"] == 1
    events = read_trace(path)
    assert [e["ev"] for e in events] == ["meta", "llm", "tool", "final"]
    assert events[0]["run_id"] == "r1"


def _mk_trace(tmp_path, name, outcome, tokens, cache_read=0):
    rec = TraceRecorder(tmp_path / name, run_id=name, model="m", pricing=Pricing(1.0, 1.0))
    rec.llm(1, Usage(input_fresh=tokens - cache_read, input_cache_read=cache_read), 1)
    rec.final(outcome)
    return tmp_path / name


def test_aggregate_tps_punishes_failures(tmp_path):
    paths = [
        _mk_trace(tmp_path, "a.jsonl", "pass", 1000),
        _mk_trace(tmp_path, "b.jsonl", "fail", 3000),
    ]
    agg = aggregate(paths)
    # TPS sums over ALL attempts (4000) / solves (1)
    assert agg["tps"] == 4000
    assert agg["pass_rate"] == 0.5
    assert agg["median_tokens_solved"] == 1000


def test_aggregate_cache_ratio(tmp_path):
    agg = aggregate([_mk_trace(tmp_path, "c.jsonl", "pass", 1000, cache_read=900)])
    assert agg["cache_read_ratio"] == 0.9
