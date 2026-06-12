"""Cluster signatures and build the evidence bundle for the proposer.

Group by exact signature match; rank by support × magnitude - a waste
cluster burning 40k tokens/run across 8 tasks outranks a 2-task failure
cluster (§6.2).
"""

from __future__ import annotations

import json
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path

from miner.signatures import RunAnalysis


@dataclass
class Cluster:
    kind: str  # "waste" | "failure"
    signature: tuple
    support: int = 0
    magnitude_tokens: int = 0
    run_ids: list[str] = field(default_factory=list)

    @property
    def score(self) -> int:
        # Failure clusters: magnitude is the full token cost of failed runs.
        return self.support * max(1, self.magnitude_tokens)

    def to_dict(self) -> dict:
        return {
            "kind": self.kind,
            "signature": list(self.signature),
            "support": self.support,
            "magnitude_tokens": self.magnitude_tokens,
            "score": self.score,
            "run_ids": self.run_ids[:10],
        }


def cluster_runs(analyses: list[RunAnalysis]) -> tuple[list[Cluster], list[Cluster]]:
    waste: dict[tuple, Cluster] = {}
    failure: dict[tuple, Cluster] = {}
    for a in analyses:
        per_run: dict[tuple, int] = defaultdict(int)
        for w in a.waste:
            per_run[(w.category, w.mechanism)] += w.magnitude_tokens
        for sig, mag in per_run.items():
            c = waste.setdefault(sig, Cluster("waste", sig))
            c.support += 1
            c.magnitude_tokens += mag
            c.run_ids.append(a.run_id)
        if a.failure:
            c = failure.setdefault(a.failure.key, Cluster("failure", a.failure.key))
            c.support += 1
            c.magnitude_tokens += a.tokens_total
            c.run_ids.append(a.run_id)
    rank = lambda d: sorted(d.values(), key=lambda c: c.score, reverse=True)
    return rank(waste), rank(failure)


def build_evidence_bundle(
    analyses: list[RunAnalysis],
    genome_path: str | Path = "kavel.toml",
    rejected_log: str | Path = "traces/rejected_edits.jsonl",
    top_n: int = 3,
) -> dict:
    """Top 3 failure + top 3 waste clusters + current genome + previously
    rejected edits (so the proposer stops re-proposing them)."""
    waste, failure = cluster_runs(analyses)
    rejected = []
    rl = Path(rejected_log)
    if rl.exists():
        rejected = [json.loads(line) for line in rl.read_text().splitlines() if line.strip()]
    return {
        "n_runs": len(analyses),
        "pass_rate": sum(1 for a in analyses if a.outcome == "pass") / len(analyses) if analyses else 0,
        "waste_clusters": [c.to_dict() for c in waste[:top_n]],
        "failure_clusters": [c.to_dict() for c in failure[:top_n]],
        "genome": Path(genome_path).read_text(encoding="utf-8"),
        "previously_rejected": rejected[-10:],
    }
