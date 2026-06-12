"""Generate the 4 launch charts into assets/ from frozen trace data.

  1. polyglot_pareto.png         - $/solve vs pass, Kavel vs OpenCode (Pro & Flash)
  2. polyglot_pass_at_budget.png - Pro anytime curve
  3. tb2_flash_pareto.png        - TB2/32 suite $ vs solves (the 88%@56% story)
  4. tb2_flash_pass_at_budget.png- TB2/32 anytime curve (per-task budget)

Usage: .venv/bin/python -m evals.make_charts
"""
from __future__ import annotations

import glob
import json
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

ASSETS = Path("assets")
ASSETS.mkdir(exist_ok=True)
N_IN, N_CACHE, N_OUT = 0.87 / 1e6, 0.0725 / 1e6, 1.74 / 1e6


def kavel_tb2():
    """Frozen Flash TB2: per-task tokens, $, solved (run kavel-tb2-flash-v3)."""
    rows = {}
    for f in glob.glob("traces/harbor-jobs/kavel-tb2-flash-v3/*/agent/kavel.trace.jsonl"):
        ev = [json.loads(l) for l in open(f)]
        fin = next((e for e in reversed(ev) if e["ev"] == "final"), None)
        task = f.split("/")[3].split("__")[0]
        r = None
        for rr in glob.glob(f"traces/harbor-jobs/kavel-tb2-flash-v3/*{task}*/verifier/reward.txt"):
            try:
                r = int(open(rr).read().strip())
            except Exception:
                pass
        if fin:
            rows[task] = {"tok": fin["tokens_total"], "usd": fin["usd_total"], "solved": r == 1}
    return rows


def oc_tb2():
    rows = {}
    for job in ("oc-tb2-flash-v3", "oc-tb2-flash-v3b"):
        for tj in glob.glob(f"traces/harbor-jobs/{job}/*/**/trajectory.json", recursive=True):
            task = tj.split("/")[2].split("__")[0]
            if task in rows:
                continue
            d = json.load(open(tj))
            fm = d.get("final_metrics") or {}
            tok = (fm.get("total_prompt_tokens") or 0) + (fm.get("total_completion_tokens") or 0)
            r = None
            for rr in glob.glob(f"traces/harbor-jobs/{job}/*{task}*/verifier/reward.txt"):
                try:
                    r = int(open(rr).read().strip())
                except Exception:
                    pass
            rows[task] = {"tok": tok, "usd": fm.get("total_cost_usd") or 0, "solved": r == 1}
    return rows


def chart_polyglot():
    """Copy the two Pro charts pro_report.py produced into assets (regenerate via it)."""
    import evals.pro_report as pr
    pr.main()
    for src, dst in (("traces/pro/pareto.png", "polyglot_pareto.png"),
                     ("traces/pro/pass_at_budget.png", "polyglot_pass_at_budget.png")):
        if Path(src).exists():
            Path(ASSETS / dst).write_bytes(Path(src).read_bytes())


def chart_tb2_pareto(kav, oc):
    ks = sum(v["solved"] for v in kav.values()); ku = sum(v["usd"] for v in kav.values())
    os_ = sum(v["solved"] for v in oc.values()); ou = sum(v["usd"] for v in oc.values())
    fig, ax = plt.subplots(figsize=(7, 5))
    ax.scatter(ku, ks, s=200, color="C0", edgecolor="k", zorder=3, label=f"Kavel  {ks}/32  ${ku:.3f}")
    ax.scatter(ou, os_, s=200, color="C3", marker="s", edgecolor="k", zorder=3,
               label=f"OpenCode  {os_}/32  ${ou:.3f}")
    ax.annotate("Kavel", (ku, ks), xytext=(6, 6), textcoords="offset points")
    ax.annotate("OpenCode", (ou, os_), xytext=(6, 6), textcoords="offset points")
    ax.set_xlabel("total suite cost ($, DeepSeek V4 Flash)"); ax.set_ylabel("tasks solved / 32")
    ax.set_title("TB2/32 - same model, same tasks: 88% of solves at 56% of cost")
    ax.grid(alpha=0.3); ax.legend()
    fig.tight_layout(); fig.savefig(ASSETS / "tb2_flash_pareto.png", dpi=130); plt.close(fig)


def chart_tb2_anytime(kav, oc):
    budgets = [50_000, 100_000, 150_000, 200_000, 250_000, 400_000, 850_000, 2_000_000]
    fig, ax = plt.subplots(figsize=(7, 5))
    for name, rows, c in (("Kavel", kav, "C0"), ("OpenCode", oc, "C3")):
        solved_costs = sorted(v["tok"] for v in rows.values() if v["solved"])
        ys = [sum(1 for t in solved_costs if t <= b) for b in budgets]
        ax.step(budgets, ys, where="post", linewidth=2, color=c, label=name, marker="o")
    ax.set_xscale("log")
    ax.set_xlabel("per-task token budget (log)"); ax.set_ylabel("tasks solved / 32")
    ax.set_title("TB2/32 anytime pass@budget (V4 Flash)")
    ax.grid(alpha=0.3, which="both"); ax.legend()
    fig.tight_layout(); fig.savefig(ASSETS / "tb2_flash_pass_at_budget.png", dpi=130); plt.close(fig)


def main():
    chart_polyglot()
    kav, oc = kavel_tb2(), oc_tb2()
    chart_tb2_pareto(kav, oc)
    chart_tb2_anytime(kav, oc)
    print("wrote:", *(p.name for p in sorted(ASSETS.glob("*.png"))))


if __name__ == "__main__":
    main()
