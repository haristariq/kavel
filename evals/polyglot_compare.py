"""Harness-vs-harness comparison on Aider Polyglot: Kavel vs reference
harnesses (Aider, OpenCode), same model + same exercises. Prints the
headline cost table and the per-exercise token comparison on exercises
every harness solved."""

from __future__ import annotations

import json
from pathlib import Path

from kavel.trace import read_trace


def _kavel_rows(trace_dir: Path, tag: str) -> dict[tuple, dict]:
    rows = {}
    for p in sorted(trace_dir.glob(f"{tag}_*.jsonl")):
        ev = read_trace(p)
        fin = next((e for e in reversed(ev) if e["ev"] == "final"), None)
        meta = next((e for e in ev if e["ev"] == "meta"), {})
        if not fin or "/" not in meta.get("task", ""):
            continue
        lang, slug = meta["task"].split("/", 1)
        rows[(lang, slug)] = {"solved": fin["outcome"] == "pass",
                              "tokens": fin["tokens_total"], "usd": fin["usd_total"]}
    return rows


def _baseline_rows(summary_path: Path) -> dict[tuple, dict]:
    s = json.loads(summary_path.read_text())
    return {(r["lang"], r["slug"]): r for r in s["rows"]}


# (display name, summary json, per-exercise rows)
HARNESSES = [
    ("Kavel", "traces/polyglot/kavel-flash_summary.json",
     lambda: _kavel_rows(Path("traces/polyglot"), "kavel-flash")),
    ("Aider", "traces/polyglot_aider/aider-flash_summary.json",
     lambda: _baseline_rows(Path("traces/polyglot_aider/aider-flash_summary.json"))),
    ("OpenCode", "traces/polyglot_opencode/opencode-flash_summary.json",
     lambda: _baseline_rows(Path("traces/polyglot_opencode/opencode-flash_summary.json"))),
]


def build_report() -> str:
    present = [(name, json.loads(Path(sp).read_text()), rf)
               for name, sp, rf in HARNESSES if Path(sp).exists()]
    rows = {name: rf() for name, _, rf in present}

    out = ["# Aider Polyglot - harness vs harness (DeepSeek V4 Flash, identical 36 exercises)\n"]
    out.append("| harness | solved | pass% | TPS (tok/solve) | CPS ($/solve) | total $ |")
    out.append("|---|---|---|---|---|---|")
    kavel_cps = None
    for name, s, _ in present:
        cps = s["cps"]
        if name == "Kavel":
            kavel_cps = cps
        out.append(f"| **{name}** | {s['solved']}/{s['attempted']} | {s['pass_rate']:.0%} | "
                   f"{s['tps']:,.0f} | ${cps:.4f} | ${s['usd_total']:.3f} |")
    if kavel_cps:
        out.append("")
        for name, s, _ in present:
            if name != "Kavel" and s["cps"]:
                out.append(f"- Kavel is **{s['cps']/kavel_cps:.2f}× cheaper per solve than {name}** "
                           f"(${kavel_cps:.4f} vs ${s['cps']:.4f}).")

    # Per-exercise tokens on exercises ALL present harnesses solved.
    names = [n for n, _, _ in present]
    common = set.intersection(*[set(rows[n]) for n in names]) if rows else set()
    all_solved = sorted(k for k in common if all(rows[n][k]["solved"] for n in names))
    out.append(f"\n## Per-exercise tokens (all {len(names)} harnesses solved: {len(all_solved)})\n")
    out.append("| exercise | " + " | ".join(names) + " |")
    out.append("|---" * (len(names) + 1) + "|")
    totals = {n: 0 for n in names}
    for k in all_solved:
        cells = []
        for n in names:
            t = rows[n][k]["tokens"]
            totals[n] += t
            cells.append(f"{t:,}")
        out.append(f"| {k[0]}/{k[1]} | " + " | ".join(cells) + " |")
    out.append("| **total** | " + " | ".join(f"**{totals[n]:,}**" for n in names) + " |")
    return "\n".join(out) + "\n"


if __name__ == "__main__":
    report = build_report()
    print(report)
    Path("report").mkdir(exist_ok=True)
    Path("report/polyglot_flash.md").write_text(report)
