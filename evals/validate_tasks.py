"""Task-set sanity checker: for every task that declares a
reference_solution, materialize it in a temp dir and assert that
(a) verify FAILS on the pristine workspace, and
(b) verify PASSES after applying the reference solution.

Run: .venv/bin/python -m evals.validate_tasks
"""

from __future__ import annotations

import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import yaml

TASKS_DIR = Path(__file__).parent / "tasks"


def _bash(script: str, cwd: Path) -> int:
    return subprocess.run(
        ["bash", "-c", script], cwd=cwd, capture_output=True, text=True, timeout=120
    ).returncode


def check_task(task_dir: Path) -> str:
    spec = yaml.safe_load((task_dir / "task.yaml").read_text(encoding="utf-8"))
    work = Path(tempfile.mkdtemp(prefix=f"taskcheck_{task_dir.name}_"))
    try:
        for name, content in (spec.get("files") or {}).items():
            p = work / name
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(content, encoding="utf-8")
        if spec.get("setup"):
            if _bash(spec["setup"], work) != 0:
                return "SETUP FAILED"
        if _bash(spec["verify"], work) == 0:
            return "BROKEN: verify passes on pristine workspace"
        if not spec.get("reference_solution"):
            return "no reference solution (skipped solvability check)"
        if _bash(spec["reference_solution"], work) != 0:
            return "BROKEN: reference solution errored"
        if _bash(spec["verify"], work) != 0:
            return "BROKEN: verify still fails after reference solution"
        return "ok"
    finally:
        shutil.rmtree(work, ignore_errors=True)


def main() -> int:
    failures = 0
    for task_dir in sorted(TASKS_DIR.iterdir()):
        if not (task_dir / "task.yaml").exists():
            continue
        status = check_task(task_dir)
        print(f"{task_dir.name:<22} {status}")
        if status.startswith(("BROKEN", "SETUP")):
            failures += 1
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
