"""Run Kavel on the Aider Polyglot benchmark (225 Exercism exercises across
6 languages) - the public board that pioneered reporting $-cost beside
%-correct.

Each exercise ships a solution stub, a hidden-but-present test file, and a
canonical `.meta/example.*`. The agent edits the stub to pass the tests;
we grade by running the test command against the PRISTINE tests (restored
after the agent finishes, exactly like Aider's harness, so tampering can't
fake a pass). The reference solution lets us sanity-check the rig offline.

Languages wired here are the self-contained ones (no per-exercise package
install): python (pytest), go (go test), rust (cargo test
--include-ignored), cpp (cmake+ctest). JavaScript (npm) and Java (gradle)
need network installs and are deferred.

Usage:
    from evals.aider_polyglot import run_polyglot
    run_polyglot("openrouter:deepseek/deepseek-v4-flash", tag="kavel-flash")
"""

from __future__ import annotations

import json
import shutil
import subprocess
import tempfile
from pathlib import Path

from kavel import agent
from kavel.adapters import make_adapter
from kavel.harness import genome_sha, load_config
from kavel.trace import TraceRecorder, aggregate

REPO = Path("/tmp/polyglot-benchmark")

# (test command, whether the exercise dir is the cwd) per language.
LANG = {
    "python": {"test": "python3 -m pytest -q {test}"},
    "go": {"test": "go test ./..."},
    "rust": {"test": "cargo test -- --include-ignored"},
    "cpp": {"test": "cmake -S . -B build -DEXERCISM_RUN_ALL_TESTS=1 >/dev/null 2>&1 && cmake --build build >/dev/null 2>&1 && ./build/{slug_underscore} 2>/dev/null || (cd build && ctest --output-on-failure)"},
}

SUPPORTED = ("python", "go", "rust", "cpp")


def exercise_dir(lang: str, slug: str) -> Path:
    return REPO / lang / "exercises" / "practice" / slug


def _read_config(ex: Path) -> dict:
    return json.loads((ex / ".meta" / "config.json").read_text())


def _instructions(ex: Path) -> str:
    parts = []
    for name in ("instructions.md", "instructions.append.md"):
        p = ex / ".docs" / name
        if p.exists():
            parts.append(p.read_text(encoding="utf-8"))
    return "\n\n".join(parts)


def materialize(lang: str, slug: str, workdir: Path) -> dict:
    """Copy the exercise into workdir minus .meta (the answer) and .docs."""
    ex = exercise_dir(lang, slug)
    cfg = _read_config(ex)
    for item in ex.iterdir():
        if item.name in (".meta", ".docs", ".approaches"):
            continue
        dest = workdir / item.name
        if item.is_dir():
            shutil.copytree(item, dest)
        else:
            shutil.copy2(item, dest)
    return cfg


def test_command(lang: str, slug: str, cfg: dict) -> str:
    test_files = cfg["files"].get("test", [])
    return LANG[lang]["test"].format(
        test=" ".join(test_files), slug_underscore=slug.replace("-", "_")
    )


def _restore_tests(lang: str, slug: str, workdir: Path, cfg: dict) -> None:
    """Grade against pristine tests: overwrite any agent edits to test files."""
    ex = exercise_dir(lang, slug)
    for rel in cfg["files"].get("test", []):
        src = ex / rel
        if src.exists():
            (workdir / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, workdir / rel)


def task_prompt(lang: str, slug: str, cfg: dict, test_cmd: str) -> str:
    sol = ", ".join(cfg["files"]["solution"])
    return (
        f"Solve this {lang} coding exercise. Edit ONLY the solution file(s) ({sol}) "
        f"so that all tests pass. Do not edit the test files.\n\n"
        f"Run the tests with:  {test_cmd}\n\n"
        f"--- exercise instructions ---\n{_instructions(exercise_dir(lang, slug))}"
    )


def run_one(lang: str, slug: str, model_spec: str, cfg_harness, out_dir: Path,
            run_tag: str, cheap_model_spec: str | None, flags: dict | None) -> Path | None:
    run_id = f"{run_tag}_{lang}_{slug}"
    trace_path = out_dir / f"{run_id}.jsonl"
    if trace_path.exists():
        last = trace_path.read_text(encoding="utf-8").strip().rsplit("\n", 1)[-1]
        if '"ev": "final"' in last:
            print(f"    CACHED {run_id}")
            return trace_path
        trace_path.unlink()

    workdir = Path(tempfile.mkdtemp(prefix=f"poly_{lang}_{slug}_"))
    try:
        cfg = materialize(lang, slug, workdir)
        test_cmd = test_command(lang, slug, cfg)
        model = make_adapter(model_spec)
        cheap = make_adapter(cheap_model_spec) if cheap_model_spec else None
        if flags:
            cfg_harness.flags.update(flags)
        rec = TraceRecorder(trace_path, run_id=run_id, model=model_spec,
                            harness_sha=genome_sha(), seed=0, task=f"{lang}/{slug}")

        def verifier() -> bool:
            _restore_tests(lang, slug, workdir, cfg)
            r = subprocess.run(["bash", "-c", test_cmd], cwd=workdir,
                               capture_output=True, text=True, timeout=300)
            return r.returncode == 0

        agent.run_task(task=task_prompt(lang, slug, cfg, test_cmd), workdir=str(workdir),
                       model=model, cfg=cfg_harness, rec=rec, cheap_model=cheap, verifier=verifier)
    finally:
        shutil.rmtree(workdir, ignore_errors=True)
    return trace_path


def run_polyglot(model_spec: str, subset: list[tuple[str, str]], tag: str = "kavel",
                 config_path: str = "kavel.toml", out_dir: str = "traces/polyglot",
                 cheap_model_spec: str | None = None, flags: dict | None = None) -> dict:
    cfg_harness = load_config(config_path)
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    traces = []
    for lang, slug in subset:
        print(f"  {tag}: {lang}/{slug}...", flush=True)
        p = run_one(lang, slug, model_spec, cfg_harness, out, tag, cheap_model_spec, flags)
        if p:
            traces.append(p)
    summary = aggregate(traces)
    summary.update(model=model_spec, run_tag=tag, n=len(subset), harness_sha=genome_sha())
    (out / f"{tag}_summary.json").write_text(json.dumps(summary, indent=2))
    return summary
