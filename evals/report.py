"""Report generation: the Pareto chart (the whole story in one image),
the waste-breakdown ablation chart, the lineage chart, and the transfer
matrix. Charts need matplotlib (`pip install kavel[report]`); the markdown
report renders without it.
"""

from __future__ import annotations

import json
from collections import defaultdict
from pathlib import Path

from miner.cluster import cluster_runs
from miner.signatures import analyze_corpus


def _load_summaries(bench_dir: str | Path) -> list[dict]:
    return [json.loads(p.read_text()) for p in sorted(Path(bench_dir).glob("*_summary.json"))]


def pareto_chart(summaries: list[dict], out_path: str | Path, frontier_ref: dict | None = None) -> Path | None:
    """x = CPS (log), y = pass rate. The self-improvement trajectory is a
    path; up-and-left is the whole story."""
    try:
        import matplotlib.pyplot as plt
    except ImportError:
        print("matplotlib not installed - skipping chart (pip install kavel[report])")
        return None
    fig, ax = plt.subplots(figsize=(8, 6))
    versions = sorted(
        (s for s in summaries if s["cps"] != float("inf")),
        key=lambda s: s["run_tag"],
    )
    xs = [s["cps"] for s in versions]
    ys = [s["pass_rate"] for s in versions]
    labels = [s["run_tag"] for s in versions]
    path_pts = [(x, y, l) for x, y, l in zip(xs, ys, labels) if l.startswith("v")]
    other_pts = [(x, y, l) for x, y, l in zip(xs, ys, labels) if not l.startswith("v")]
    for x, y, l in other_pts:
        ax.scatter(x, y, s=80, zorder=3)
        ax.annotate(l, (x, y), textcoords="offset points", xytext=(8, 6))
    if path_pts:
        ax.plot([p[0] for p in path_pts], [p[1] for p in path_pts], "o-", color="tab:red", zorder=4)
        for x, y, l in path_pts:
            ax.annotate(l, (x, y), textcoords="offset points", xytext=(8, 6), color="tab:red")
    if frontier_ref:
        ax.axhline(frontier_ref["pass_rate"], ls="--", color="gray", alpha=0.6)
        ax.annotate(f"frontier ref ({frontier_ref.get('label', '')})",
                    (ax.get_xlim()[0], frontier_ref["pass_rate"]), xytext=(6, 6),
                    textcoords="offset points", color="gray")
    ax.set_xscale("log")
    ax.set_xlabel("Cost per solve (USD, log scale)")
    ax.set_ylabel("Pass rate")
    ax.set_title("Kavel: the efficiency frontier (up and left wins)")
    ax.grid(True, alpha=0.3)
    out_path = Path(out_path)
    fig.savefig(out_path, dpi=150, bbox_inches="tight")
    plt.close(fig)
    return out_path


def waste_chart(trace_dir: str | Path, out_path: str | Path) -> Path | None:
    try:
        import matplotlib.pyplot as plt
    except ImportError:
        return None
    analyses = analyze_corpus(sorted(Path(trace_dir).glob("*.jsonl")))
    totals: dict[str, int] = defaultdict(int)
    for a in analyses:
        for w in a.waste:
            totals[w.category] += w.magnitude_tokens
    if not totals:
        return None
    cats = sorted(totals, key=totals.get, reverse=True)
    fig, ax = plt.subplots(figsize=(8, 4.5))
    ax.bar(cats, [totals[c] / 1000 for c in cats], color="tab:orange")
    ax.set_ylabel("estimated waste (k tokens)")
    ax.set_title(f"Waste taxonomy across {len(analyses)} runs")
    fig.savefig(out_path, dpi=150, bbox_inches="tight")
    plt.close(fig)
    return Path(out_path)


def lineage_chart(summaries: list[dict], out_path: str | Path) -> Path | None:
    """TPS + pass rate vs. self-improvement round (run_tags v0, v1, ...)."""
    try:
        import matplotlib.pyplot as plt
    except ImportError:
        return None
    rounds = sorted(
        (s for s in summaries if s["run_tag"].startswith("v") and s["run_tag"][1:].isdigit()),
        key=lambda s: int(s["run_tag"][1:]),
    )
    if len(rounds) < 2:
        return None
    fig, ax1 = plt.subplots(figsize=(8, 4.5))
    x = [int(s["run_tag"][1:]) for s in rounds]
    ax1.plot(x, [s["tps"] for s in rounds], "o-", color="tab:blue", label="TPS")
    ax1.set_xlabel("self-improvement round")
    ax1.set_ylabel("tokens per solve", color="tab:blue")
    ax2 = ax1.twinx()
    ax2.plot(x, [s["pass_rate"] for s in rounds], "s--", color="tab:green", label="pass rate")
    ax2.set_ylabel("pass rate", color="tab:green")
    ax2.set_ylim(0, 1.05)
    ax1.set_title("Lineage: the harness getting cheaper without getting worse")
    fig.savefig(out_path, dpi=150, bbox_inches="tight")
    plt.close(fig)
    return Path(out_path)


def transfer_matrix(summaries: list[dict]) -> str:
    """Markdown portability report card: rows = models, cols = harness
    versions, cells = pass rate / TPS / CPS."""
    cells: dict[tuple[str, str], dict] = {}
    models, versions = [], []
    for s in summaries:
        m, v = s["model"], s["run_tag"]
        if m not in models:
            models.append(m)
        if v not in versions:
            versions.append(v)
        cells[(m, v)] = s
    lines = ["| model \\ harness | " + " | ".join(versions) + " |",
             "|---" * (len(versions) + 1) + "|"]
    for m in models:
        row = [m]
        for v in versions:
            s = cells.get((m, v))
            row.append(f"{s['pass_rate']:.0%} / {s['tps']:,.0f} tok / ${s['cps']:.3f}" if s else "-")
        lines.append("| " + " | ".join(row) + " |")
    return "\n".join(lines)


def markdown_report(bench_dir: str | Path, trace_dir: str | Path, out_path: str | Path) -> Path:
    summaries = _load_summaries(bench_dir)
    analyses = analyze_corpus(sorted(Path(trace_dir).glob("*.jsonl")))
    waste, failure = cluster_runs(analyses)
    parts = ["# Kavel report\n"]
    if summaries:
        parts.append("## Runs\n")
        parts.append("| tag | split | model | pass | TPS | CPS | median tok (solved) | cache read |")
        parts.append("|---|---|---|---|---|---|---|---|")
        for s in summaries:
            tps = f"{s['tps']:,.0f}" if s["tps"] != float("inf") else "∞"
            cps = f"${s['cps']:.4f}" if s["cps"] != float("inf") else "∞"
            parts.append(
                f"| {s['run_tag']} | {s['split']} | {s['model']} | {s['pass_rate']:.0%} "
                f"| {tps} | {cps} | {s['median_tokens_solved']:,} | {s['cache_read_ratio']:.0%} |"
            )
        parts.append("\n## Transfer matrix\n")
        parts.append(transfer_matrix(summaries))
    if waste:
        parts.append("\n## Waste ledger (top clusters, support × magnitude)\n")
        parts.append("| category | mechanism | support | magnitude (tok) |")
        parts.append("|---|---|---|---|")
        for c in waste[:7]:
            parts.append(f"| {c.signature[0]} | {c.signature[1]} | {c.support} | {c.magnitude_tokens:,} |")
    if failure:
        parts.append("\n## Failure clusters\n")
        parts.append("| verifier cause | behavior | mechanism | support |")
        parts.append("|---|---|---|---|")
        for c in failure[:7]:
            parts.append(f"| {c.signature[0]} | {c.signature[1]} | {c.signature[2]} | {c.support} |")
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text("\n".join(parts) + "\n", encoding="utf-8")
    return out_path
