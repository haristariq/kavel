"""V4 Pro campaign: aggregate results JSON + Pareto + pass@budget charts.

Judges $/solve at a COMMON normalized price (both harnesses' tokens priced at
the reachable price-sort floor 0.87/1.74/M, cache 0.0725/M) so the comparison
reflects harness efficiency, not routing luck. Actual-billed reported alongside.

Usage: .venv/bin/python -m evals.pro_report
"""
from __future__ import annotations

import json
import glob
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

# Common normalized price (reachable price-sort floor for v4-pro), $/token
N_IN, N_CACHE, N_OUT = 0.87 / 1e6, 0.0725 / 1e6, 1.74 / 1e6


def norm_cost(fresh: int, cache: int, out: int) -> float:
    return fresh * N_IN + cache * N_CACHE + out * N_OUT


def kavel_polyglot(tag: str) -> dict:
    """Per-exercise: solved, tokens, fresh/cache/out, actual usd."""
    rows = {}
    for f in sorted(glob.glob(f"traces/polyglot/{tag}_*.jsonl")):
        ev = [json.loads(l) for l in open(f)]
        meta = next((e for e in ev if e["ev"] == "meta"), {})
        fin = next((e for e in reversed(ev) if e["ev"] == "final"), None)
        if not fin or "/" not in meta.get("task", ""):
            continue
        key = meta["task"]
        rows[key] = {
            "solved": fin["outcome"] == "pass",
            "tokens": fin["tokens_total"],
            "fresh": fin.get("tokens_in_fresh", 0),
            "cache": fin.get("tokens_in_cache_read", 0),
            "out": fin.get("tokens_out", 0),
            "usd_actual": fin["usd_total"],
        }
    return rows


def opencode_polyglot(summary_path: str) -> dict:
    if not Path(summary_path).exists():
        return {}
    s = json.loads(Path(summary_path).read_text())
    rows = {}
    for r in s.get("rows", []):
        key = f"{r['lang']}/{r['slug']}"
        # OpenCode's tokens_in is FRESH (cache excluded; reconciled vs billed
        # cost). Do NOT subtract cache_read from it.
        fresh = r.get("tokens_in", r.get("prompt_tokens", 0)) or 0
        cache = r.get("cache_read", r.get("cached_tokens", 0)) or 0
        out = r.get("tokens_out", r.get("completion_tokens", 0)) or 0
        # Reasoning tokens are billed at the output rate but weren't captured in
        # tokens_out; recover them from the reported total and fold into output
        # so OpenCode isn't under-costed (was a ~142,796-token omission).
        total = r.get("tokens", 0) or 0
        reasoning = max(0, total - fresh - cache - out)
        out = out + reasoning
        rows[key] = {
            "solved": bool(r.get("solved")),
            "tokens": fresh + cache + out,
            "fresh": fresh,
            "cache": cache,
            "out": out,
            "usd_actual": r.get("cost", r.get("usd", 0)) or 0,
        }
    return rows


def summarize(rows: dict, label: str) -> dict:
    n = len(rows)
    solved = [k for k in rows if rows[k]["solved"]]
    s = len(solved)
    tok_solved = sum(rows[k]["tokens"] for k in solved)
    norm = sum(norm_cost(rows[k]["fresh"], rows[k]["cache"], rows[k]["out"]) for k in rows)
    norm_solved = sum(norm_cost(rows[k]["fresh"], rows[k]["cache"], rows[k]["out"]) for k in solved)
    actual = sum(rows[k]["usd_actual"] for k in rows)
    return {
        "label": label, "n": n, "solved": s,
        "pass_rate": s / n if n else 0,
        "tok_per_solve": tok_solved / s if s else 0,
        "norm_usd_total": norm, "norm_usd_per_solve": norm_solved / s if s else 0,
        "actual_usd_total": actual,
    }


def main():
    out = Path("traces/pro")
    out.mkdir(parents=True, exist_ok=True)
    configs = {
        "Kavel-Pro": kavel_polyglot("pro-gate"),
        "Kavel-Flash": kavel_polyglot("kavel-flash3"),
        "OpenCode-Pro": opencode_polyglot("traces/polyglot_opencode/oc-pro-gate_summary.json"),
        "OpenCode-Flash": opencode_polyglot("traces/polyglot_opencode/opencode-flash_summary.json"),
    }
    results = {}
    print(f"{'config':16} {'pass':>8} {'tok/solve':>10} {'norm $/solve':>13} {'actual $':>9}")
    for name, rows in configs.items():
        if not rows:
            print(f"{name:16} (no data)"); continue
        s = summarize(rows, name); results[name] = s
        print(f"{name:16} {s['solved']:>3}/{s['n']:<4} {s['tok_per_solve']:>10,.0f} "
              f"{s['norm_usd_per_solve']:>13.4f} {s['actual_usd_total']:>9.4f}")

    # G1 verdict
    kp, op = results.get("Kavel-Pro"), results.get("OpenCode-Pro")
    if kp and op:
        dpass = kp["solved"] - op["solved"]
        cheaper = kp["norm_usd_per_solve"] <= op["norm_usd_per_solve"]
        g1 = (abs(dpass) <= 1) and cheaper
        results["G1"] = {
            "pass_delta": dpass, "kavel_norm_cps": kp["norm_usd_per_solve"],
            "opencode_norm_cps": op["norm_usd_per_solve"],
            "kavel_cheaper_or_equal": cheaper, "PASS": g1,
            "branch": "held" if g1 else ("inversion" if abs(dpass) <= 1 else "inversion"),
        }
        print(f"\nG1: Δpass={dpass} | Kavel ${kp['norm_usd_per_solve']:.4f}/solve vs "
              f"OpenCode ${op['norm_usd_per_solve']:.4f}/solve | PASS={g1}")

    (out / "pro_results.json").write_text(json.dumps(results, indent=2))

    # Pareto chart: $/solve (x) vs pass rate (y)
    fig, ax = plt.subplots(figsize=(7, 5))
    marks = {"Kavel-Pro": ("o", "C0"), "OpenCode-Pro": ("s", "C3"),
             "Kavel-Flash": ("o", "C0"), "OpenCode-Flash": ("s", "C3")}
    for name, s in results.items():
        if name == "G1" or not isinstance(s, dict) or "norm_usd_per_solve" not in s:
            continue
        if s["norm_usd_per_solve"] <= 0:  # no fresh/cache/out split (pre-instrumentation data)
            continue
        m, c = marks.get(name, ("x", "C7"))
        alpha = 1.0 if "Pro" in name else 0.4
        ax.scatter(s["norm_usd_per_solve"], s["pass_rate"] * 100, marker=m, s=140,
                   color=c, alpha=alpha, edgecolor="k", zorder=3,
                   label=f"{name} ({s['solved']}/{s['n']})")
        ax.annotate(name, (s["norm_usd_per_solve"], s["pass_rate"] * 100),
                    fontsize=8, xytext=(5, 5), textcoords="offset points")
    ax.set_xlabel("normalized $/solve (lower=better)"); ax.set_ylabel("pass rate %")
    ax.set_title("Polyglot/36 Pareto - Kavel vs OpenCode (V4 Pro & Flash)")
    ax.grid(alpha=0.3); ax.legend(fontsize=8)
    fig.tight_layout(); fig.savefig(out / "pareto.png", dpi=130); plt.close(fig)

    # pass@budget: solves achievable at per-exercise $ budget B
    fig, ax = plt.subplots(figsize=(7, 5))
    for name in ("Kavel-Pro", "OpenCode-Pro"):
        rows = configs.get(name)
        if not rows:
            continue
        costs = sorted(norm_cost(r["fresh"], r["cache"], r["out"])
                       for k, r in rows.items() if r["solved"])
        xs = [0] + costs + [costs[-1] * 1.2 if costs else 1]
        ys = [sum(1 for c in costs if c <= x) for x in xs]
        ax.step(xs, ys, where="post", label=name, linewidth=2)
    ax.set_xlabel("per-exercise normalized $ budget"); ax.set_ylabel("exercises solved")
    ax.set_title("pass@budget - Polyglot/36 (V4 Pro)")
    ax.grid(alpha=0.3); ax.legend()
    fig.tight_layout(); fig.savefig(out / "pass_at_budget.png", dpi=130); plt.close(fig)
    print(f"\nwrote {out}/pro_results.json, pareto.png, pass_at_budget.png")


if __name__ == "__main__":
    main()
