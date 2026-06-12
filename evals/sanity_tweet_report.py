"""Aggregate the SanityHarness tweet matrix from the v2 runs.

Joins SanityHarness external grades (eval-results/tweet-*/summary.json) with
token usage captured per-agent:
  - OpenCode: parse_usage over the teed `--format json` event stream.
  - Kavel:    the trace 'final' event (tokens + usd).

$/solve convention matches the TB2 headline (total cost / solved, amortizing
failures). Pro cost is also normalized to the common price-sort floor
(0.87 / 0.0725 / 1.74 per M for fresh / cache / out) for an apples-to-apples
Pro comparison, exactly as evals/pro_report.py does.
"""

from __future__ import annotations

import glob
import json
import os
import re
from pathlib import Path

from evals.opencode_baseline import parse_usage

N_IN, N_CACHE, N_OUT = 0.87 / 1e6, 0.0725 / 1e6, 1.74 / 1e6
KAVEL = Path(__file__).resolve().parent.parent
# SanityHarness is an external benchmark repo; point at its eval-results via
# SANITY_DIR (the grades live in $SANITY_DIR/eval-results/<run>/summary.json).
SANITY = Path(os.environ.get("SANITY_DIR", "/tmp/SanityHarness"))

_FNAME = re.compile(r"sanity-eval-(go|rust|typescript)-(.+)-\d+_\d+\.(?:json|jsonl)$")


def _slug_from_trace(path: str) -> str | None:
    m = _FNAME.search(Path(path).name)
    return f"{m.group(1)}/{m.group(2)}" if m else None


def external_solved(result_dir: str) -> dict[str, bool]:
    """Map slug -> passed, from SanityHarness's own grading."""
    s = json.loads((SANITY / "eval-results" / result_dir / "summary.json").read_text())
    out = {}
    for t in s.get("results", s.get("tasks", [])):
        out[t["task"]] = bool(t.get("passed"))  # 'task' is already 'lang/slug'
    return out


def opencode_rows(trace_dir: str) -> dict[str, dict]:
    rows = {}
    for f in glob.glob(str(KAVEL / "traces/sanity-v2" / trace_dir / "*.json")):
        slug = _slug_from_trace(f)
        if not slug:
            continue
        total, cost, tin, tout, tcache = parse_usage(Path(f).read_text())
        reasoning = max(0, total - tin - tcache - tout)  # billed at output rate
        out = tout + reasoning
        rows[slug] = {"fresh": tin, "cache": tcache, "out": out,
                      "tokens": tin + tcache + out, "usd_actual": cost}
    return rows


def kavel_rows(trace_dir: str) -> dict[str, dict]:
    rows = {}
    for f in glob.glob(str(KAVEL / "traces/sanity-v2" / trace_dir / "*.jsonl")):
        slug = _slug_from_trace(f)
        if not slug:
            continue
        ev = [json.loads(l) for l in open(f)]
        fin = next((e for e in reversed(ev) if e.get("ev") == "final"), None)
        if not fin:
            continue
        rows[slug] = {
            "fresh": fin.get("tokens_in_fresh", 0),
            "cache": fin.get("tokens_in_cache_read", 0),
            "out": fin.get("tokens_out", 0),
            "tokens": fin.get("tokens_total", 0),
            "usd_actual": fin.get("usd_total", 0.0),
        }
    return rows


def kavel_flash_rows() -> dict[str, dict]:
    """Existing Kavel-Flash run (traces/sanity), deduped: prefer a trace with a
    'final' event, else latest mtime."""
    best = {}
    for f in glob.glob(str(KAVEL / "traces/sanity" / "*.jsonl")):
        slug = _slug_from_trace(f)
        if not slug or slug not in CANON:  # exclude non-canonical (errgroup-limit)
            continue
        ev = [json.loads(l) for l in open(f)]
        fin = next((e for e in reversed(ev) if e.get("ev") == "final"), None)
        cand = {"has_final": bool(fin), "mtime": Path(f).stat().st_mtime,
                "fresh": fin.get("tokens_in_fresh", 0) if fin else 0,
                "cache": fin.get("tokens_in_cache_read", 0) if fin else 0,
                "out": fin.get("tokens_out", 0) if fin else 0,
                "tokens": fin.get("tokens_total", 0) if fin else 0,
                "usd_actual": fin.get("usd_total", 0.0) if fin else 0.0}
        prev = best.get(slug)
        if prev is None or (cand["has_final"] and not prev["has_final"]) or \
           (cand["has_final"] == prev["has_final"] and cand["mtime"] > prev["mtime"]):
            best[slug] = cand
    return best


def kavel_flash_grades() -> dict[str, bool]:
    out = {}
    for d in ("kavel-go", "kavel-rust", "kavel-ts"):
        p = SANITY / "eval-results" / d / "summary.json"
        if not p.exists():
            continue
        for t in json.loads(p.read_text()).get("results", []):
            out[t["task"]] = bool(t.get("passed"))
    return out


CANON = [
    "go/bank-account", "go/dining-philosophers", "go/parallel-letter-frequency",
    "go/react", "go/singleflight", "rust/circular-buffer", "rust/doubly-linked-list",
    "rust/generational-arena", "rust/macros", "rust/parallel-letter-frequency",
    "rust/regex-lite", "typescript/csv-lite", "typescript/forth", "typescript/glob",
    "typescript/promise-pool", "typescript/react",
]


def summarize(label: str, rows: dict, solved_map: dict[str, bool]) -> dict:
    n = len(rows)
    solved = sum(1 for s in rows if solved_map.get(s))
    tok_total = sum(r["tokens"] for r in rows.values())
    usd_total = sum(r["usd_actual"] for r in rows.values())
    norm_total = sum(r["fresh"] * N_IN + r["cache"] * N_CACHE + r["out"] * N_OUT
                     for r in rows.values())
    return {
        "label": label, "attempted": n, "solved": solved,
        "tok_per_solve": tok_total / solved if solved else 0,
        "actual_usd_per_solve": usd_total / solved if solved else 0,
        "norm_usd_per_solve": norm_total / solved if solved else 0,
        "tok_total": tok_total, "actual_usd_total": usd_total,
        "norm_usd_total": norm_total,
        "missing_grade": [s for s in rows if s not in solved_map],
    }


def main():
    configs = [
        ("Kavel-Flash", kavel_flash_rows(), kavel_flash_grades()),
        ("Kavel-Pro", kavel_rows("kavel-pro"), external_solved("tweet-kavel-pro")),
        ("OpenCode-Flash", opencode_rows("oc-flash"), external_solved("tweet-oc-flash")),
        ("OpenCode-Pro", opencode_rows("oc-pro"), external_solved("tweet-oc-pro")),
    ]
    print(f"{'config':16} {'solved':>8} {'tok/solve':>11} "
          f"{'actual $/s':>11} {'norm $/s':>10} {'attempted':>9}")
    results = {}
    for label, rows, solved_map in configs:
        if not rows:
            print(f"{label:16}   (no traces yet)")
            continue
        s = summarize(label, rows, solved_map)
        results[label] = s
        print(f"{label:16} {s['solved']:>3}/{s['attempted']:<4} "
              f"{s['tok_per_solve']:>11,.0f} {s['actual_usd_per_solve']:>11.4f} "
              f"{s['norm_usd_per_solve']:>10.4f} {s['attempted']:>9}")
    (KAVEL / "traces/sanity-v2/tweet_results.json").write_text(json.dumps(results, indent=2))


if __name__ == "__main__":
    main()


