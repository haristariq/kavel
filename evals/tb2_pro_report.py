"""Aggregate TB2-Pro / 32 for both harnesses from harbor job dirs.

Same accounting as the published Flash TB2 headline (validated: reproduces
Kavel-Flash 6,372,535 tok / $0.4586 exactly):
  - reward (solved) from result.json reward_stats.reward["1.0"]
  - Kavel tokens/cost from each task's agent/kavel.trace.jsonl 'final' event
  - OpenCode tokens/cost from agent/opencode.txt via parse_usage (step_finish
    totals include reasoning; part.cost is authoritative)

$/solve = total cost / solved (TB2 headline convention). Pro cost also
normalized to the common price-sort floor (0.87 / 0.0725 / 1.74 per M).
"""

from __future__ import annotations

import glob
import json
from pathlib import Path

from evals.opencode_baseline import parse_usage

N_IN, N_CACHE, N_OUT = 0.87 / 1e6, 0.0725 / 1e6, 1.74 / 1e6


def solved_set(job: str) -> set[str]:
    r = json.loads(Path(f"traces/harbor-jobs/{job}/result.json").read_text())
    ev = list(r["stats"]["evals"].values())[0]
    return set(ev["reward_stats"]["reward"].get("1.0", []))


def kavel_job(job: str) -> dict[str, dict]:
    rows = {}
    for f in glob.glob(f"traces/harbor-jobs/{job}/*/agent/kavel.trace.jsonl"):
        task = Path(f).parts[-3]  # <task>__<hash>
        ev = [json.loads(l) for l in open(f)]
        fin = next((e for e in reversed(ev) if e.get("ev") == "final"), None)
        if not fin:
            continue
        rows[task] = {"fresh": fin.get("tokens_in_fresh", 0),
                      "cache": fin.get("tokens_in_cache_read", 0),
                      "out": fin.get("tokens_out", 0),
                      "tokens": fin.get("tokens_total", 0),
                      "usd_actual": fin.get("usd_total", 0.0)}
    return rows


def opencode_job(job: str) -> dict[str, dict]:
    rows = {}
    for f in glob.glob(f"traces/harbor-jobs/{job}/*/agent/opencode.txt"):
        task = Path(f).parts[-3]
        total, cost, tin, tout, tcache = parse_usage(Path(f).read_text())
        reasoning = max(0, total - tin - tcache - tout)
        out = tout + reasoning
        rows[task] = {"fresh": tin, "cache": tcache, "out": out,
                      "tokens": tin + tcache + out, "usd_actual": cost}
    return rows


def summarize(label: str, rows: dict, solved: set[str]) -> dict:
    n = len(rows)
    s = sum(1 for t in rows if t in solved)
    tok = sum(r["tokens"] for r in rows.values())
    usd = sum(r["usd_actual"] for r in rows.values())
    norm = sum(r["fresh"] * N_IN + r["cache"] * N_CACHE + r["out"] * N_OUT
               for r in rows.values())
    return {"label": label, "attempted": n, "solved": s,
            "tok_total": tok, "actual_usd_total": usd, "norm_usd_total": norm,
            "tok_per_solve": tok / s if s else 0,
            "actual_usd_per_solve": usd / s if s else 0,
            "norm_usd_per_solve": norm / s if s else 0}


def main():
    configs = [
        ("Kavel-Pro", kavel_job("kavel-tb2-pro-v1"), solved_set("kavel-tb2-pro-v1")),
        ("OpenCode-Pro", opencode_job("oc-tb2-pro-v1"), solved_set("oc-tb2-pro-v1")),
    ]
    print(f"{'config':14} {'solved':>7} {'tok/solve':>11} "
          f"{'actual $/s':>11} {'norm $/s':>10} {'tok_total':>13} {'actual $':>9}")
    out = {}
    for label, rows, solved in configs:
        sm = summarize(label, rows, solved)
        out[label] = sm
        print(f"{label:14} {sm['solved']:>2}/{sm['attempted']:<3} "
              f"{sm['tok_per_solve']:>11,.0f} {sm['actual_usd_per_solve']:>11.4f} "
              f"{sm['norm_usd_per_solve']:>10.4f} {sm['tok_total']:>13,} "
              f"{sm['actual_usd_total']:>9.4f}")
    Path("traces/harbor-jobs/tb2_pro_results.json").write_text(json.dumps(out, indent=2))


if __name__ == "__main__":
    main()
