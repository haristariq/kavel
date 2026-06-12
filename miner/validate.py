"""Two-stage validator + Pareto-gated acceptance + the PR mechanic (§6.4-6.5).

Stage 1 (screen): each candidate runs held-in only, 1 seed. Discard if
pass rate drops or TPS worsens.
Stage 2 (confirm): survivors run held-in + held-out, 2 seeds.

Accept iff TPS_heldout improves AND pass rate does not regress on either
split beyond the pre-registered noise margin. Every accepted edit becomes
a real PR against the repo with the audit record and before/after metrics
in the body - the git history is the experiment log.

Anti-gaming guard (§10): any accepted edit whose TPS gain comes mostly
from shortened FAILED runs is flagged in the PR body so "quit faster"
can't masquerade as a discovery.
"""

from __future__ import annotations

import json
import re
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path

NOISE_MARGIN_TASKS = 1  # pre-registered: pass-rate regression tolerance
TPS_NOISE_MARGIN = 0.10  # pre-registered: held-out TPS must improve by >10%.
# Round 2 taught this the hard way: a candidate was gate-accepted on a -1.7%
# held-out delta while its held-in confirm re-run was 2x worse than its own
# screen run - observed seed variance on a 12-task set swamps single-digit
# percentage deltas. Never accept an edit smaller than the error bars.


@dataclass
class GateResult:
    accepted: bool
    reason: str
    flags: list[str]


def screen_gate(baseline: dict, candidate: dict) -> GateResult:
    if candidate["solved"] < baseline["solved"]:
        return GateResult(False, f"screen: solves dropped {baseline['solved']} -> {candidate['solved']}", [])
    if candidate["tps"] >= baseline["tps"]:
        return GateResult(False, f"screen: TPS worsened {baseline['tps']:.0f} -> {candidate['tps']:.0f}", [])
    return GateResult(True, "screen passed", [])


def confirm_gate(
    baseline_in: dict, baseline_out: dict, cand_in: dict, cand_out: dict,
    noise_margin_tasks: int = NOISE_MARGIN_TASKS,
    tps_margin: float = TPS_NOISE_MARGIN,
) -> GateResult:
    flags = []
    required = baseline_out["tps"] * (1 - tps_margin)
    if cand_out["tps"] >= required:
        return GateResult(False, f"confirm: held-out TPS improvement below the "
                          f"pre-registered {tps_margin:.0%} noise margin "
                          f"({baseline_out['tps']:.0f} -> {cand_out['tps']:.0f})", [])
    if cand_in["tps"] > baseline_in["tps"] * (1 + tps_margin):
        flags.append(f"held-in TPS worsened beyond margin ({baseline_in['tps']:.0f} -> {cand_in['tps']:.0f})")
    for name, base, cand in (("held-in", baseline_in, cand_in), ("held-out", baseline_out, cand_out)):
        if cand["solved"] < base["solved"] - noise_margin_tasks:
            return GateResult(False, f"confirm: {name} pass rate regressed beyond noise margin "
                              f"({base['solved']} -> {cand['solved']} solves)", [])
    # Anti-gaming: did the TPS gain come mostly from cheaper *failures*?
    base_fail = baseline_out["tokens_total"] - baseline_out["median_tokens_solved"] * baseline_out["solved"]
    cand_fail = cand_out["tokens_total"] - cand_out["median_tokens_solved"] * cand_out["solved"]
    total_delta = baseline_out["tokens_total"] - cand_out["tokens_total"]
    if total_delta > 0 and (base_fail - cand_fail) > 0.7 * total_delta:
        flags.append("quit-fast: >70% of the token saving came from shortened failed runs")
    if cand_out["median_tokens_solved"] > baseline_out["median_tokens_solved"]:
        flags.append("median tokens on solved tasks did not improve (gain is failure-side)")
    return GateResult(True, "confirm passed", flags)


def log_rejection(audit: dict, reason: str, path: str | Path = "traces/rejected_edits.jsonl") -> None:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    with p.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps({**audit, "rejected_because": reason}) + "\n")


def metrics_table(baseline: dict, candidate: dict, split: str) -> str:
    rows = [
        ("pass rate", f"{baseline['pass_rate']:.1%}", f"{candidate['pass_rate']:.1%}"),
        ("TPS (tokens/solve)", f"{baseline['tps']:,.0f}", f"{candidate['tps']:,.0f}"),
        ("CPS (USD/solve)", f"${baseline['cps']:.4f}", f"${candidate['cps']:.4f}"),
        ("median tokens (solved)", f"{baseline['median_tokens_solved']:,}", f"{candidate['median_tokens_solved']:,}"),
        ("cache read ratio", f"{baseline['cache_read_ratio']:.1%}", f"{candidate['cache_read_ratio']:.1%}"),
    ]
    out = [f"| metric ({split}) | baseline | candidate |", "|---|---|---|"]
    out += [f"| {m} | {b} | {c} |" for m, b, c in rows]
    return "\n".join(out)


def open_pr(
    candidate_toml: str,
    audit: dict,
    body_tables: str,
    gate_flags: list[str],
    round_n: int,
    repo_dir: str | Path = ".",
    genome_path: str = "kavel.toml",
) -> str:
    """Create branch -> commit genome edit -> open PR via gh. Returns PR URL.

    Falls back to writing the PR materials to traces/pr_drafts/ when gh or
    a remote is unavailable, so the loop works offline too.
    """
    repo_dir = Path(repo_dir)
    slug = re.sub(r"[^a-z0-9]+", "-", audit.get("targeted_cluster", "edit").lower()).strip("-")[:40]
    branch = f"kavel-loop/round-{round_n}-{slug}"
    title = f"[kavel-loop r{round_n}] {audit.get('expected_effect', 'genome edit')[:70]}"
    body = (
        f"## Audit record\n```json\n{json.dumps(audit, indent=2)}\n```\n\n"
        f"## Benchmark delta\n{body_tables}\n\n"
        + (("## Validator flags\n" + "\n".join(f"- ⚠️ {f}" for f in gate_flags) + "\n\n") if gate_flags else "")
        + "Accepted by the model-free validator: TPS improved on held-out with no pass-rate "
        "regression beyond the pre-registered noise margin. Trace artifacts in `traces/`.\n"
    )
    try:
        def git(*args: str) -> str:
            r = subprocess.run(["git", *args], cwd=repo_dir, capture_output=True, text=True, timeout=60)
            if r.returncode != 0:
                raise RuntimeError(r.stderr.strip())
            return r.stdout.strip()

        base = git("rev-parse", "--abbrev-ref", "HEAD")
        git("checkout", "-b", branch)
        (repo_dir / genome_path).write_text(candidate_toml, encoding="utf-8")
        git("add", genome_path)
        git("commit", "-m", title)
        git("push", "-u", "origin", branch)
        with tempfile.NamedTemporaryFile("w", suffix=".md", delete=False) as fh:
            fh.write(body)
            body_file = fh.name
        r = subprocess.run(
            ["gh", "pr", "create", "--title", title, "--body-file", body_file, "--base", base],
            cwd=repo_dir, capture_output=True, text=True, timeout=120,
        )
        git("checkout", base)
        if r.returncode == 0:
            return r.stdout.strip()
        raise RuntimeError(r.stderr.strip())
    except (RuntimeError, OSError) as e:
        drafts = Path(repo_dir) / "traces" / "pr_drafts"
        drafts.mkdir(parents=True, exist_ok=True)
        (drafts / f"round_{round_n}.md").write_text(f"# {title}\n\n{body}", encoding="utf-8")
        (drafts / f"round_{round_n}.kavel.toml").write_text(candidate_toml, encoding="utf-8")
        return f"[no remote PR: {e}] draft written to traces/pr_drafts/round_{round_n}.md"
