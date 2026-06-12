"""Failure + waste signature extraction - deterministic-first (§6.1-6.2).

Roughly 80% of mining is these heuristics over trace JSONL: cheap,
reproducible, no LLM. An LLM pass does attribution on top clusters only.

Waste taxonomy:
    REREAD        re-consuming unchanged content
    BIGOBS        oversized observations dominating context
    RETRY_LOOP    ≥3 same/similar failed commands
    WANDER        exploration with no filesystem state change
    OVERVERIFY    re-running already-passing checks
    LATE_ARTIFACT budget spent before required output exists
    VERBOSE       output tokens far above per-turn norm
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

from kavel.trace import read_trace

CHARS_PER_TOKEN = 4  # observation chars -> token estimate for magnitudes


@dataclass
class WasteSignature:
    category: str
    mechanism: str
    magnitude_tokens: int
    run_id: str


@dataclass
class FailureSignature:
    verifier_cause: str
    agent_behavior: str
    mechanism: str
    run_id: str

    @property
    def key(self) -> tuple[str, str, str]:
        return (self.verifier_cause, self.agent_behavior, self.mechanism)


@dataclass
class RunAnalysis:
    run_id: str
    outcome: str
    tokens_total: int
    waste: list[WasteSignature] = field(default_factory=list)
    failure: FailureSignature | None = None


def _percentile(values: list[float], p: float) -> float:
    if not values:
        return 0.0
    values = sorted(values)
    idx = min(len(values) - 1, int(p / 100 * len(values)))
    return values[idx]


def analyze_run(events: list[dict], out_p90: float | None = None) -> RunAnalysis:
    meta = next((e for e in events if e["ev"] == "meta"), {})
    fin = next((e for e in reversed(events) if e["ev"] == "final"), {})
    run_id = meta.get("run_id", "?")
    tools = [e for e in events if e["ev"] == "tool"]
    llms = [e for e in events if e["ev"] == "llm"]
    mids = [e for e in events if e["ev"] == "middleware"]
    govs = [e for e in events if e["ev"] == "governor"]
    a = RunAnalysis(run_id, fin.get("outcome", "?"), fin.get("tokens_total", 0))

    # REREAD: dedupe hits show what *would* have been re-consumed.
    reread = sum(t["obs_chars_raw"] for t in tools if t.get("dedupe_hit"))
    if reread:
        a.waste.append(WasteSignature("REREAD", "re-read unchanged content", reread // CHARS_PER_TOKEN, run_id))

    # BIGOBS: chars the diet removed (pre-diet, this IS the context bloat).
    bigobs = sum(max(0, t["obs_chars_raw"] - t["obs_chars_sent"]) for t in tools)
    if bigobs:
        a.waste.append(WasteSignature("BIGOBS", "oversized tool output", bigobs // CHARS_PER_TOKEN, run_id))

    # RETRY_LOOP: retry-guard triggers + cmd_hash collision runs (≥3).
    retry_blocks = [m for m in mids if m.get("kind") == "retry_guard"]
    hash_runs = [h for h, n in Counter(t["cmd_hash"] for t in tools).items() if n >= 3]
    if retry_blocks or hash_runs:
        n = len(retry_blocks) + sum(Counter(t["cmd_hash"] for t in tools)[h] - 2 for h in hash_runs)
        avg_turn = (sum(l["in_fresh"] + l["out"] for l in llms) // max(1, len(llms)))
        a.waste.append(WasteSignature("RETRY_LOOP", "repeated same/similar commands", n * avg_turn, run_id))

    # WANDER: no-progress redirects fired; magnitude = streak × avg turn cost.
    wander = [m for m in mids if m.get("kind") == "loop_breaker" and "progress" in m.get("detail", "")]
    if wander:
        avg_turn = (sum(l["in_fresh"] + l["out"] for l in llms) // max(1, len(llms)))
        a.waste.append(WasteSignature("WANDER", "exploration without state change", len(wander) * 8 * avg_turn, run_id))

    # OVERVERIFY: same cmd_hash re-run after a prior exit-0 of that hash.
    seen_pass: set[str] = set()
    over = 0
    for t in tools:
        h = t["cmd_hash"]
        if h in seen_pass:
            over += t["obs_chars_sent"]
        if t.get("exit_code") == 0:
            seen_pass.add(h)
    if over:
        a.waste.append(WasteSignature("OVERVERIFY", "re-ran already-passing checks", over // CHARS_PER_TOKEN, run_id))

    # LATE_ARTIFACT: budget fraction when the first edit_file landed.
    first_edit_turn = next((t["turn"] for t in tools if t["name"] == "edit_file"), None)
    if first_edit_turn is not None:
        tier_at = next((g for g in govs if g["turn"] <= first_edit_turn and g["tier"] in ("halftime", "wrapup")), None)
        if tier_at:
            a.waste.append(
                WasteSignature("LATE_ARTIFACT", f"first artifact write at tier {tier_at['tier']}",
                               int(a.tokens_total * tier_at["budget_spent"] * 0.5), run_id)
            )
    elif fin.get("outcome") == "fail" and tools:
        a.waste.append(WasteSignature("LATE_ARTIFACT", "no artifact write at all", a.tokens_total // 2, run_id))

    # VERBOSE: turns whose output tokens exceed the corpus p90.
    if out_p90:
        excess = sum(l["out"] - out_p90 for l in llms if l["out"] > out_p90)
        if excess > 0:
            a.waste.append(WasteSignature("VERBOSE", "output tokens above per-turn norm", int(excess), run_id))

    if a.outcome == "fail":
        a.failure = _failure_signature(events, a, run_id)
    return a


def _failure_signature(events: list[dict], a: RunAnalysis, run_id: str) -> FailureSignature:
    govs = [e for e in events if e["ev"] == "governor"]
    checkers = [e for e in events if e["ev"] == "checker"]
    evidences = [e for e in events if e["ev"] == "evidence"]
    if any(g["tier"] == "exhausted" for g in govs):
        cause = "budget_exhausted"
    elif checkers and checkers[-1]["verdict"] == "NOT_DONE":
        cause = "checker_rejected"
    elif evidences and not evidences[-1]["reproduced"]:
        cause = "evidence_not_reproduced"
    elif evidences or checkers:
        cause = "verifier_failed_after_done"
    else:
        cause = "no_done_claim"
    dominant = max(a.waste, key=lambda w: w.magnitude_tokens, default=None)
    behavior = dominant.mechanism if dominant else "clean_failure"
    mechanism = dominant.category if dominant else "NONE"
    return FailureSignature(cause, behavior, mechanism, run_id)


def analyze_corpus(trace_paths: list[Path]) -> list[RunAnalysis]:
    """Two passes: corpus-level p90 of per-turn output tokens, then per-run."""
    all_events = [read_trace(p) for p in trace_paths]
    solved_outs = [
        float(l["out"])
        for events in all_events
        if any(e["ev"] == "final" and e["outcome"] == "pass" for e in events)
        for l in events
        if l["ev"] == "llm"
    ]
    out_p90 = _percentile(solved_outs, 90) if solved_outs else None
    return [analyze_run(events, out_p90) for events in all_events]
