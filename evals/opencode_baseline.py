"""Third harness baseline: OpenCode + DeepSeek V4 Flash on the same
polyglot exercises, for the harness-vs-harness cost comparison.

OpenCode (SST, v1.14) runs headless via `opencode run --format json`,
emitting newline-delimited events; every `step_finish` carries exact
`tokens` and `cost`, so cost accounting is authoritative (no text
scraping). Same protocol as the Aider baseline: edit the stub, grade
against PRISTINE tests, bill at OpenRouter V4 pricing.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

from evals.aider_polyglot import (_restore_tests, exercise_dir, materialize,
                                  test_command)

OPENCODE = str(Path.home() / ".opencode" / "bin" / "opencode")


def parse_usage(stdout: str) -> tuple[int, float, int, int, int]:
    """Sum tokens + cost across step_finish events; also return the
    input/cache-read/output split so $/solve can be normalized at a common
    per-token price (input-heavy harnesses are cache-confounded otherwise)."""
    tokens = 0
    cost = 0.0
    tin = tout = tcache = 0
    for line in stdout.splitlines():
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            ev = json.loads(line)
        except json.JSONDecodeError:
            continue
        if ev.get("type") == "step_finish":
            part = ev.get("part", {})
            tk = part.get("tokens", {})
            tokens += tk.get("total", 0)
            cost += part.get("cost", 0.0)
            tin += tk.get("input", 0) or 0
            tout += tk.get("output", 0) or 0
            tcache += (tk.get("cache", {}) or {}).get("read", 0) or 0
    return tokens, cost, tin, tout, tcache


def run_one(lang: str, slug: str, model: str, out_dir: Path, tag: str) -> dict:
    rec_path = out_dir / f"{tag}_{lang}_{slug}.json"
    if rec_path.exists():
        print(f"    CACHED {tag}_{lang}_{slug}")
        return json.loads(rec_path.read_text())

    workdir = Path(tempfile.mkdtemp(prefix=f"oc_{lang}_{slug}_"))
    try:
        cfg = materialize(lang, slug, workdir)
        test_cmd = test_command(lang, slug, cfg)
        instr = (exercise_dir(lang, slug) / ".docs" / "instructions.md").read_text(encoding="utf-8")
        sol = ", ".join(cfg["files"]["solution"])
        prompt = (f"{instr}\n\nEdit only {sol} so that this passes: {test_cmd}\n"
                  "Do not edit the test files. Verify by running that command.")
        cmd = [OPENCODE, "run", "-m", model, "--dangerously-skip-permissions",
               "--format", "json", "--dir", str(workdir), prompt]
        try:
            r = subprocess.run(cmd, capture_output=True, text=True, timeout=400,
                               env={**os.environ})
            stdout = r.stdout
        except subprocess.TimeoutExpired as e:
            stdout = e.stdout if isinstance(e.stdout, str) else ""
        tokens, cost, tin, tout, tcache = parse_usage(stdout)

        _restore_tests(lang, slug, workdir, cfg)
        graded = subprocess.run(["bash", "-c", test_cmd], cwd=workdir,
                               capture_output=True, text=True, timeout=300)
        row = {"lang": lang, "slug": slug, "solved": graded.returncode == 0,
               "tokens": tokens, "usd": round(cost, 6),
               "tokens_in": tin, "tokens_out": tout, "cache_read": tcache}
    finally:
        shutil.rmtree(workdir, ignore_errors=True)
    rec_path.write_text(json.dumps(row))
    return row


def run_opencode(model: str, subset: list[tuple[str, str]], tag: str = "opencode",
                 out_dir: str = "traces/polyglot_opencode") -> dict:
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    rows = []
    for lang, slug in subset:
        print(f"  {tag}: {lang}/{slug}...", flush=True)
        rows.append(run_one(lang, slug, model, out, tag))
    solved = sum(1 for r in rows if r["solved"])
    tok = sum(r["tokens"] for r in rows)
    usd = sum(r["usd"] for r in rows)
    summary = {
        "harness": "opencode", "model": model, "run_tag": tag, "attempted": len(rows),
        "solved": solved, "pass_rate": solved / len(rows) if rows else 0,
        "tokens_total": tok, "usd_total": round(usd, 4),
        "tps": tok / solved if solved else float("inf"),
        "cps": usd / solved if solved else float("inf"),
        "rows": rows,
    }
    (out / f"{tag}_summary.json").write_text(json.dumps(summary, indent=2))
    return summary
