"""Final harness comparison on Aider Polyglot (DeepSeek V4 Flash, 36 exercises).

Compares Kavel (after the execution-based verification fix) against the
fixed baselines Aider and OpenCode, plus Kavel-before to show the fix's
impact. Reports the headline table, the fair commonly-solved token metric
(immune to the quit-fast confound), and a Go-section before/after.
"""

from __future__ import annotations

import json
import statistics
from pathlib import Path

from kavel.trace import read_trace


def kavel_rows(tag: str) -> dict:
    rows = {}
    for p in sorted(Path("traces/polyglot").glob(f"{tag}_*.jsonl")):
        ev = read_trace(p)
        fin = next((e for e in reversed(ev) if e["ev"] == "final"), None)
        meta = next((e for e in ev if e["ev"] == "meta"), {})
        if not fin or "/" not in meta.get("task", ""):
            continue
        lang, slug = meta["task"].split("/", 1)
        rows[(lang, slug)] = {"solved": fin["outcome"] == "pass",
                              "tokens": fin["tokens_total"], "usd": fin["usd_total"]}
    return rows


def baseline_rows(path: str) -> dict:
    s = json.loads(Path(path).read_text())
    return {(r["lang"], r["slug"]): r for r in s["rows"]}


def summary(rows: dict) -> dict:
    solved = [k for k in rows if rows[k]["solved"]]
    n = len(rows)
    tok = sum(rows[k]["tokens"] for k in rows)
    usd = sum(rows[k]["usd"] for k in rows)
    return {"n": n, "solved": len(solved), "pass": len(solved) / n if n else 0,
            "tps": tok / len(solved) if solved else float("inf"),
            "cps": usd / len(solved) if solved else float("inf"), "usd": usd}


def main():
    configs = {}
    if Path("traces/polyglot/kavel-flash3_summary.json").exists():
        configs["Kavel (fixed)"] = kavel_rows("kavel-flash3")
    configs["Kavel (before)"] = kavel_rows("kavel-flash")
    configs["Aider"] = baseline_rows("traces/polyglot_aider/aider-flash_summary.json")
    configs["OpenCode"] = baseline_rows("traces/polyglot_opencode/opencode-flash_summary.json")

    print("# Harness comparison - DeepSeek V4 Flash, 36 polyglot exercises\n")
    print(f"{'harness':16} {'solved':>8} {'pass%':>6} {'tok/solve':>10} {'$/solve':>9} {'total$':>8}")
    for name, rows in configs.items():
        s = summary(rows)
        print(f"{name:16} {s['solved']:>3}/{s['n']:<4} {s['pass']:>5.0%} {s['tps']:>10,.0f} "
              f"{s['cps']:>9.4f} {s['usd']:>8.3f}")

    # Fair metric: tokens on exercises EVERY harness solved (no quit-fast confound)
    names = list(configs)
    common = set.intersection(*[set(r) for r in configs.values()])
    all_solved = sorted(k for k in common if all(configs[n][k]["solved"] for n in names))
    print(f"\n## Median tokens on commonly-solved exercises (n={len(all_solved)}, quit-fast-immune)\n")
    for name in names:
        med = statistics.median([configs[name][k]["tokens"] for k in all_solved]) if all_solved else 0
        tot = sum(configs[name][k]["tokens"] for k in all_solved)
        print(f"  {name:16} median {med:>9,.0f}  total {tot:>10,}")

    # Go-section before/after (the fix target)
    if "Kavel (fixed)" in configs:
        print("\n## Go section: before vs after the verification fix\n")
        b, a = configs["Kavel (before)"], configs["Kavel (fixed)"]
        gb = ga = 0
        for k in sorted(b):
            if k[0] != "go":
                continue
            if b[k]["solved"] and k in a and a[k]["solved"]:
                gb += b[k]["tokens"]; ga += a[k]["tokens"]
                print(f"  go/{k[1]:22} before {b[k]['tokens']:>9,} -> after {a[k]['tokens']:>9,}  "
                      f"({a[k]['tokens']/max(1,b[k]['tokens']):.2f}x)")
        if gb:
            print(f"  {'GO TOTAL':26} before {gb:>9,} -> after {ga:>9,}  ({ga/gb:.2f}x)")


if __name__ == "__main__":
    main()
