"""Kavel CLI: run · bench · mine · propose · validate · audit · report · replay."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="kavel", description="The efficiency-frontier harness.")
    sub = p.add_subparsers(dest="cmd", required=True)

    run_p = sub.add_parser("run", help="run the agent on one task in a directory")
    run_p.add_argument("--task", required=True, help="task description (or @file.md)")
    run_p.add_argument("--workdir", default=".")
    run_p.add_argument("--model", required=True, help="provider:model, e.g. openrouter:qwen/qwen3-coder")
    run_p.add_argument("--cheap-model", default=None, help="checker/compactor model spec")
    run_p.add_argument("--config", default="kavel.toml")
    run_p.add_argument("--trace", default=None, help="trace output path")
    run_p.add_argument("--record", default=None, help="record LLM calls to this file (or set KAVEL_RECORD=1)")
    run_p.add_argument("--replay", default=None, help="replay LLM calls from a recording instead of any API")

    bench_p = sub.add_parser("bench", help="run the frozen benchmark")
    bench_p.add_argument("--model", required=True)
    bench_p.add_argument("--cheap-model", default=None)
    bench_p.add_argument("--config", default="kavel.toml")
    bench_p.add_argument("--tasks", default=None, help="tasks.yaml path")
    bench_p.add_argument("--split", default="all", choices=["held_in", "held_out", "all"])
    bench_p.add_argument("--seeds", default=None, help="comma-separated, e.g. 1,2")
    bench_p.add_argument("--tag", default="bench", help="run tag (v0, v1... draw the lineage path)")
    bench_p.add_argument("--out", default="traces/bench")
    bench_p.add_argument("--off", default="", help="comma-separated mechanism flags to disable "
                         "(recon,diet,dedupe,governor,retry_guard,loop_breaker,compaction,checker)")

    mine_p = sub.add_parser("mine", help="mine failure + waste signatures from traces")
    mine_p.add_argument("--traces", default="traces/bench")
    mine_p.add_argument("--out", default="traces/evidence_bundle.json")
    mine_p.add_argument("--config", default="kavel.toml")

    prop_p = sub.add_parser("propose", help="emit the proposer prompt (coach mode) or run --self")
    prop_p.add_argument("--bundle", default="traces/evidence_bundle.json")
    prop_p.add_argument("--self", dest="self_mode", action="store_true",
                        help="subject model proposes its own fixes (the honest ablation)")
    prop_p.add_argument("--model", default=None, help="proposer model spec for --self")
    prop_p.add_argument("--k", type=int, default=3)
    prop_p.add_argument("--out", default="traces/candidates")

    val_p = sub.add_parser("validate", help="two-stage validation of candidate genomes; opens a PR on accept")
    val_p.add_argument("--candidates", default="traces/candidates")
    val_p.add_argument("--model", required=True)
    val_p.add_argument("--cheap-model", default=None)
    val_p.add_argument("--baseline-config", default="kavel.toml")
    val_p.add_argument("--round", type=int, default=1)
    val_p.add_argument("--seeds", default="1", help="screen seeds (confirm always adds held_out)")
    val_p.add_argument("--out", default="traces/validate")

    audit_p = sub.add_parser("audit", help="audit one trace: cost, waste, event timeline")
    audit_p.add_argument("trace")

    rep_p = sub.add_parser("report", help="generate charts + markdown report")
    rep_p.add_argument("--bench", default="traces/bench")
    rep_p.add_argument("--traces", default="traces/bench")
    rep_p.add_argument("--out", default="report")

    replay_p = sub.add_parser("replay", help="re-run a recorded trajectory offline at zero cost")
    replay_p.add_argument("recording", help="*.calls.jsonl recording file")
    replay_p.add_argument("--task", required=True)
    replay_p.add_argument("--workdir", default=".")
    replay_p.add_argument("--config", default="kavel.toml")
    replay_p.add_argument("--trace", default=None)

    args = p.parse_args(argv)
    return {
        "run": _cmd_run, "bench": _cmd_bench, "mine": _cmd_mine,
        "propose": _cmd_propose, "validate": _cmd_validate, "audit": _cmd_audit,
        "report": _cmd_report, "replay": _cmd_replay,
    }[args.cmd](args)


def _flags(off: str) -> dict[str, bool]:
    return {name.strip(): False for name in off.split(",") if name.strip()}


def _cmd_run(args) -> int:
    from kavel import agent
    from kavel.adapters import make_adapter
    from kavel.harness import genome_sha, load_config
    from kavel.trace import TraceRecorder

    task = args.task
    if task.startswith("@"):
        task = Path(task[1:]).read_text(encoding="utf-8")
    model_spec = f"replay:{args.replay}" if args.replay else args.model
    model = make_adapter(model_spec, record_path=args.record)
    cfg = load_config(args.config)
    trace_path = args.trace or f"traces/run_{Path(args.workdir).resolve().name}.jsonl"
    rec = TraceRecorder(trace_path, run_id=Path(trace_path).stem, model=args.model,
                        harness_sha=genome_sha(), task=task[:80])
    cheap = make_adapter(args.cheap_model) if args.cheap_model and not args.replay else None
    result = agent.run_task(task, args.workdir, model, cfg, rec, cheap_model=cheap)
    print(f"outcome={result.outcome} done_accepted={result.done_accepted} turns={result.turns}")
    print(f"trace: {trace_path}")
    return 0 if result.outcome == "pass" else 1


def _cmd_bench(args) -> int:
    from evals.run import EVALS_DIR, run_benchmark

    seeds = [int(s) for s in args.seeds.split(",")] if args.seeds else None
    summary = run_benchmark(
        model_spec=args.model, config_path=args.config,
        tasks_yaml=args.tasks or EVALS_DIR / "tasks.yaml", split=args.split,
        seeds=seeds, out_dir=args.out, run_tag=args.tag,
        cheap_model_spec=args.cheap_model, flags=_flags(args.off),
    )
    print(json.dumps(summary, indent=2))
    return 0


def _cmd_mine(args) -> int:
    from miner.cluster import build_evidence_bundle
    from miner.signatures import analyze_corpus

    paths = sorted(Path(args.traces).glob("*.jsonl"))
    if not paths:
        print(f"no traces in {args.traces}", file=sys.stderr)
        return 1
    bundle = build_evidence_bundle(analyze_corpus(paths), genome_path=args.config)
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_text(json.dumps(bundle, indent=2), encoding="utf-8")
    print(f"evidence bundle ({bundle['n_runs']} runs) -> {args.out}")
    for c in bundle["waste_clusters"]:
        print(f"  waste: {c['signature']} support={c['support']} magnitude={c['magnitude_tokens']:,}")
    for c in bundle["failure_clusters"]:
        print(f"  failure: {c['signature']} support={c['support']}")
    return 0


def _cmd_propose(args) -> int:
    from miner.propose import propose_self, render_prompt, write_candidates

    bundle = json.loads(Path(args.bundle).read_text(encoding="utf-8"))
    if not args.self_mode:
        # Coach mode: print the prompt for an interactive Claude Code session
        # (Max plan, zero marginal cost). Paste the output into `--out`.
        print(render_prompt(bundle, args.k))
        return 0
    if not args.model:
        print("--self requires --model", file=sys.stderr)
        return 1
    from kavel.adapters import make_adapter

    candidates = propose_self(bundle, make_adapter(args.model), args.k)
    paths = write_candidates(candidates, args.out)
    print(f"{len(paths)} candidates -> {args.out}")
    return 0


def _cmd_validate(args) -> int:
    from evals.run import run_benchmark
    from miner.validate import (confirm_gate, log_rejection, metrics_table,
                                open_pr, screen_gate)

    seeds = [int(s) for s in args.seeds.split(",")]
    out = Path(args.out)
    kw = dict(model_spec=args.model, cheap_model_spec=args.cheap_model, out_dir=out)

    print("== baseline (screen split) ==")
    base_in = run_benchmark(config_path=args.baseline_config, split="held_in",
                            seeds=seeds, run_tag="base", **kw)
    base_out = None
    accepted = []
    for cand_path in sorted(Path(args.candidates).glob("candidate_*.toml")):
        audit_path = cand_path.with_suffix("").with_suffix(".audit.json")
        audit = json.loads(audit_path.read_text()) if audit_path.exists() else {}
        tag = cand_path.stem
        print(f"== screen {tag} ==")
        cand_in = run_benchmark(config_path=str(cand_path), split="held_in",
                                seeds=seeds, run_tag=f"{tag}_in", **kw)
        gate = screen_gate(base_in, cand_in)
        print(f"   {gate.reason}")
        if not gate.accepted:
            log_rejection(audit, gate.reason)
            continue
        if base_out is None:
            base_out = run_benchmark(config_path=args.baseline_config, split="held_out",
                                     seeds=[1, 2], run_tag="base_out", **kw)
        print(f"== confirm {tag} ==")
        cand_in2 = run_benchmark(config_path=str(cand_path), split="held_in",
                                 seeds=[1, 2], run_tag=f"{tag}_confirm_in", **kw)
        cand_out = run_benchmark(config_path=str(cand_path), split="held_out",
                                 seeds=[1, 2], run_tag=f"{tag}_confirm_out", **kw)
        gate = confirm_gate(base_in, base_out, cand_in2, cand_out)
        print(f"   {gate.reason}" + (f" flags={gate.flags}" if gate.flags else ""))
        if not gate.accepted:
            log_rejection(audit, gate.reason)
            continue
        tables = (metrics_table(base_in, cand_in2, "held-in") + "\n\n"
                  + metrics_table(base_out, cand_out, "held-out"))
        url = open_pr(cand_path.read_text(encoding="utf-8"), audit, tables, gate.flags, args.round)
        print(f"   ACCEPTED -> {url}")
        accepted.append(tag)
    print(f"accepted {len(accepted)} candidate(s): {accepted or 'none'}")
    return 0


def _cmd_audit(args) -> int:
    from kavel.trace import read_trace
    from miner.signatures import analyze_run

    events = read_trace(args.trace)
    for e in events:
        if e["ev"] in ("meta", "governor", "compaction", "middleware", "evidence", "checker", "final"):
            print(json.dumps(e))
    a = analyze_run(events)
    print(f"\noutcome={a.outcome} tokens={a.tokens_total:,}")
    for w in sorted(a.waste, key=lambda w: -w.magnitude_tokens):
        print(f"  waste {w.category:<13} ~{w.magnitude_tokens:>8,} tok  ({w.mechanism})")
    if a.failure:
        print(f"  failure signature: {a.failure.key}")
    return 0


def _cmd_report(args) -> int:
    from evals.report import (_load_summaries, lineage_chart, markdown_report,
                              pareto_chart, waste_chart)

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    summaries = _load_summaries(args.bench)
    md = markdown_report(args.bench, args.traces, out / "report.md")
    print(f"report -> {md}")
    for name, result in [
        ("pareto", pareto_chart(summaries, out / "pareto.png")),
        ("waste", waste_chart(args.traces, out / "waste.png")),
        ("lineage", lineage_chart(summaries, out / "lineage.png")),
    ]:
        if result:
            print(f"{name} chart -> {result}")
    return 0


def _cmd_replay(args) -> int:
    from kavel import agent
    from kavel.adapters import ReplayAdapter
    from kavel.harness import load_config
    from kavel.trace import TraceRecorder

    task = args.task
    if task.startswith("@"):
        task = Path(task[1:]).read_text(encoding="utf-8")
    trace_path = args.trace or "traces/replay.jsonl"
    Path(trace_path).unlink(missing_ok=True)
    rec = TraceRecorder(trace_path, run_id="replay", model="replay", task=task[:80])
    result = agent.run_task(task, args.workdir, ReplayAdapter(args.recording),
                            load_config(args.config), rec)
    print(f"outcome={result.outcome} turns={result.turns} (replayed offline, $0)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
