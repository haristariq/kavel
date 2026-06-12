import json

from kavel.trace import Pricing, TraceRecorder, Usage
from miner.cluster import build_evidence_bundle, cluster_runs
from miner.propose import parse_candidates, render_prompt
from miner.signatures import analyze_corpus
from miner.validate import confirm_gate, screen_gate


def _wasteful_trace(tmp_path, name, outcome="fail"):
    rec = TraceRecorder(tmp_path / name, run_id=name, model="m", pricing=Pricing(1, 1))
    for t in range(1, 5):
        rec.llm(t, Usage(input_fresh=2000, output=300), 1)
        rec.tool(t, "bash", "deadbeef", obs_chars_raw=50_000, obs_chars_sent=4000,
                 dieted=True, dedupe_hit=(t == 4), exit_code=0)
    rec.middleware(3, "retry_guard", "blocked exact retry of cmd deadbeef")
    rec.governor(4, "wrapup", 0.85)
    rec.final(outcome)
    return tmp_path / name


def test_waste_taxonomy_detection(tmp_path):
    analyses = analyze_corpus([_wasteful_trace(tmp_path, "w1.jsonl")])
    cats = {w.category for w in analyses[0].waste}
    assert {"REREAD", "BIGOBS", "RETRY_LOOP", "OVERVERIFY", "LATE_ARTIFACT"} <= cats
    assert analyses[0].failure is not None
    assert analyses[0].failure.verifier_cause == "no_done_claim"


def test_clustering_ranks_by_support_times_magnitude(tmp_path):
    paths = [_wasteful_trace(tmp_path, f"w{i}.jsonl") for i in range(3)]
    waste, failure = cluster_runs(analyze_corpus(paths))
    assert waste[0].support == 3
    assert waste[0].score >= waste[-1].score
    assert failure[0].support == 3


def test_evidence_bundle_includes_genome_and_rejections(tmp_path):
    genome = tmp_path / "kavel.toml"
    genome.write_text("[budget]\nmax_tokens_per_task = 250000\n")
    rejected = tmp_path / "rejected.jsonl"
    rejected.write_text(json.dumps({"edited_surface": "diet.max_obs_chars"}) + "\n")
    analyses = analyze_corpus([_wasteful_trace(tmp_path, "w1.jsonl")])
    bundle = build_evidence_bundle(analyses, genome_path=genome, rejected_log=rejected)
    assert "max_tokens_per_task" in bundle["genome"]
    assert bundle["previously_rejected"][0]["edited_surface"] == "diet.max_obs_chars"
    prompt = render_prompt(bundle)
    assert "TOKENS-PER-SOLVE" in prompt and "max_tokens_per_task" in prompt


def test_parse_candidates():
    text = """Here are my proposals.

```candidate
{"targeted_cluster": "BIGOBS", "edited_surface": "diet.max_obs_chars", "expected_effect": "smaller obs", "regression_risk": "low"}
```toml
[diet]
max_obs_chars = 4000
```

```candidate
{"targeted_cluster": "X"}
```toml
this is [ not valid toml
```
"""
    cands = parse_candidates(text)
    assert len(cands) == 1
    assert cands[0]["audit"]["targeted_cluster"] == "BIGOBS"
    assert "max_obs_chars = 4000" in cands[0]["toml"]


BASE = dict(solved=10, pass_rate=0.5, tps=10_000, cps=0.1, tokens_total=100_000,
            median_tokens_solved=5_000, cache_read_ratio=0.5)


def test_screen_gate():
    assert screen_gate(BASE, {**BASE, "tps": 8_000}).accepted
    assert not screen_gate(BASE, {**BASE, "tps": 12_000}).accepted
    assert not screen_gate(BASE, {**BASE, "solved": 8, "tps": 8_000}).accepted


def test_confirm_gate_accepts_and_flags_quit_fast():
    cand_in = {**BASE, "tps": 8_000}
    # held-out gain comes mostly from cheaper failures: same solved-task
    # median, total tokens down 20k with failure-side down 20k.
    cand_out = {**BASE, "tps": 8_000, "tokens_total": 80_000, "median_tokens_solved": 5_000}
    g = confirm_gate(BASE, BASE, cand_in, cand_out)
    assert g.accepted
    assert any("quit-fast" in f for f in g.flags)


def test_confirm_gate_rejects_passrate_regression_beyond_margin():
    cand = {**BASE, "tps": 8_000, "solved": 8}
    g = confirm_gate(BASE, BASE, cand, cand)
    assert not g.accepted
