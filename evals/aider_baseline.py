"""Reference baseline: run the Aider harness itself on the same polyglot
exercises + model, so we get an apples-to-apples cost comparison against
Kavel (the harness-vs-harness experiment).

Aider is installed in a separate venv (.venv-aider, Python 3.11) because
its deps conflict with Kavel's. We drive its CLI per exercise with the
same edit-then-auto-test loop its leaderboard uses, grade against PRISTINE
tests (restored after), and parse Aider's own token/cost report from
stdout. Both harnesses bill at OpenRouter V4 pricing, so cost is directly
comparable.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

from evals.aider_polyglot import (_restore_tests, exercise_dir,
                                  materialize, test_command)

AIDER = str(Path(__file__).parent.parent / ".venv-aider" / "bin" / "aider")
TOK_RE = re.compile(r"Tokens:\s*([\d.]+)([kM]?)\s*sent,\s*([\d.]+)([kM]?)\s*received")
COST_RE = re.compile(r"Cost:\s*\$[\d.]+\s*message,\s*\$([\d.]+)\s*session")


def _num(val: str, suffix: str) -> int:
    n = float(val) * {"k": 1_000, "M": 1_000_000, "": 1}[suffix]
    return int(n)


def parse_usage(stdout: str) -> tuple[int, float]:
    """Total billed tokens (Σ sent+received per turn) and final session $."""
    tokens = sum(_num(s, ss) + _num(r, rs) for s, ss, r, rs in TOK_RE.findall(stdout))
    costs = COST_RE.findall(stdout)
    return tokens, float(costs[-1]) if costs else 0.0


def run_one(lang: str, slug: str, model: str, out_dir: Path, tag: str) -> dict:
    rec_path = out_dir / f"{tag}_{lang}_{slug}.json"
    if rec_path.exists():
        print(f"    CACHED {tag}_{lang}_{slug}")
        return json.loads(rec_path.read_text())

    workdir = Path(tempfile.mkdtemp(prefix=f"aider_{lang}_{slug}_"))
    try:
        cfg = materialize(lang, slug, workdir)
        test_cmd = test_command(lang, slug, cfg)
        instr = (exercise_dir(lang, slug) / ".docs" / "instructions.md").read_text(encoding="utf-8")
        sol_files = cfg["files"]["solution"]
        cmd = [
            AIDER, "--model", model, "--yes-always", "--no-git", "--no-check-update",
            "--no-show-release-notes", "--no-analytics", "--test-cmd", test_cmd, "--auto-test",
            "--message", f"{instr}\nEdit {', '.join(sol_files)} so the tests pass.",
            *sol_files,
        ]
        try:
            r = subprocess.run(cmd, cwd=workdir, capture_output=True, text=True,
                               timeout=400, env={**os.environ})
            stdout = r.stdout + r.stderr
        except subprocess.TimeoutExpired as e:
            stdout = (e.stdout or "") + (e.stderr or "") if isinstance(e.stdout, str) else ""
        tokens, cost = parse_usage(stdout)

        _restore_tests(lang, slug, workdir, cfg)
        graded = subprocess.run(["bash", "-c", test_cmd], cwd=workdir,
                               capture_output=True, text=True, timeout=300)
        solved = graded.returncode == 0
        row = {"lang": lang, "slug": slug, "solved": solved, "tokens": tokens, "usd": cost}
    finally:
        shutil.rmtree(workdir, ignore_errors=True)
    rec_path.write_text(json.dumps(row))
    return row


def run_aider(model: str, subset: list[tuple[str, str]], tag: str = "aider",
              out_dir: str = "traces/polyglot_aider") -> dict:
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
        "harness": "aider", "model": model, "run_tag": tag, "attempted": len(rows),
        "solved": solved, "pass_rate": solved / len(rows) if rows else 0,
        "tokens_total": tok, "usd_total": round(usd, 4),
        "tps": tok / solved if solved else float("inf"),
        "cps": usd / solved if solved else float("inf"),
        "rows": rows,
    }
    (out / f"{tag}_summary.json").write_text(json.dumps(summary, indent=2))
    return summary
