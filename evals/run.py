"""Benchmark orchestrator: runs a model × harness config over the frozen
task set, writes one JSONL trace per (task, seed), and aggregates metrics.

Local tasks (evals/tasks/<id>/task.yaml) run in a temp workdir: files are
materialized, setup runs, the agent works, then the task's verify command
decides pass/fail. The same orchestration drives Harbor tasks via
evals/tb_agent.py when tasks.yaml says source: harbor.
"""

from __future__ import annotations

import json
import subprocess
import tempfile
import shutil
from pathlib import Path

import yaml

from kavel import agent
from kavel.adapters import make_adapter
from kavel.harness import genome_sha, load_config
from kavel.trace import TraceRecorder, aggregate

EVALS_DIR = Path(__file__).parent


def load_split(tasks_yaml: str | Path = EVALS_DIR / "tasks.yaml") -> dict:
    with open(tasks_yaml, encoding="utf-8") as fh:
        return yaml.safe_load(fh)


def _materialize(task_id: str, workdir: Path) -> dict:
    spec = yaml.safe_load((EVALS_DIR / "tasks" / task_id / "task.yaml").read_text(encoding="utf-8"))
    for name, content in (spec.get("files") or {}).items():
        p = workdir / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(content, encoding="utf-8")
    if spec.get("setup"):
        r = subprocess.run(["bash", "-c", spec["setup"]], cwd=workdir, capture_output=True, text=True, timeout=120)
        if r.returncode != 0:
            raise RuntimeError(f"setup failed for {task_id}: {r.stderr[-500:]}")
    return spec


def run_one(
    task_id: str,
    model_spec: str,
    cfg,
    seed: int,
    out_dir: Path,
    run_tag: str,
    cheap_model_spec: str | None = None,
    keep_workdir: bool = False,
) -> Path:
    run_id = f"{run_tag}_s{seed}_{task_id}"
    trace_path = out_dir / f"{run_id}.jsonl"
    if trace_path.exists():
        # Resumable: don't re-pay for completed runs. Loud, because a stale
        # trace under the same tag silently masquerades as a fresh result.
        # Interrupted traces (no final event) are deleted and re-run.
        last = trace_path.read_text(encoding="utf-8").strip().rsplit("\n", 1)[-1]
        if '"ev": "final"' in last:
            print(f"    CACHED - reusing existing {trace_path} (delete it or change --tag to re-run)")
            return trace_path
        print(f"    INCOMPLETE - re-running {trace_path}")
        trace_path.unlink()

    workdir = Path(tempfile.mkdtemp(prefix=f"kavel_{task_id}_"))
    try:
        spec = _materialize(task_id, workdir)
        model = make_adapter(model_spec)
        cheap = make_adapter(cheap_model_spec) if cheap_model_spec else None
        rec = TraceRecorder(
            trace_path, run_id=run_id, model=model_spec,
            harness_sha=genome_sha(), seed=seed, task=task_id,
        )

        def verifier() -> bool:
            r = subprocess.run(
                ["bash", "-c", spec["verify"]], cwd=workdir,
                capture_output=True, text=True, timeout=120,
            )
            return r.returncode == 0

        agent.run_task(
            task=spec["description"], workdir=str(workdir), model=model,
            cfg=cfg, rec=rec, cheap_model=cheap, verifier=verifier,
        )
    finally:
        if not keep_workdir:
            shutil.rmtree(workdir, ignore_errors=True)
    return trace_path


def run_benchmark(
    model_spec: str,
    config_path: str = "kavel.toml",
    tasks_yaml: str | Path = EVALS_DIR / "tasks.yaml",
    split: str = "held_in",  # held_in | held_out | all
    seeds: list[int] | None = None,
    out_dir: str | Path = "traces/bench",
    run_tag: str = "bench",
    cheap_model_spec: str | None = None,
    flags: dict[str, bool] | None = None,
) -> dict:
    split_cfg = load_split(tasks_yaml)
    if split_cfg.get("source", "local") != "local":
        raise NotImplementedError(
            "harbor source runs through `harbor run --agent-import-path evals.tb_agent:KavelAgent` "
            "(see evals/tb_agent.py); this orchestrator drives local tasks"
        )
    task_ids = {
        "held_in": split_cfg["held_in"],
        "held_out": split_cfg["held_out"],
        "all": split_cfg["held_in"] + split_cfg["held_out"],
    }[split]
    seeds = seeds or split_cfg.get("seeds", [1])
    cfg = load_config(config_path)
    if flags:
        cfg.flags.update(flags)

    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    traces = []
    for seed in seeds:
        for task_id in task_ids:
            print(f"  running {task_id} (seed {seed})...", flush=True)
            traces.append(
                run_one(task_id, model_spec, cfg, seed, out_dir, run_tag, cheap_model_spec)
            )
    summary = aggregate(traces)
    summary.update(model=model_spec, split=split, seeds=seeds, run_tag=run_tag,
                   harness_sha=genome_sha(), flags=flags or {})
    (out_dir / f"{run_tag}_{split}_summary.json").write_text(json.dumps(summary, indent=2))
    return summary
