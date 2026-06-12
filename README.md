# Kavel

[![tests](https://github.com/haristariq/kavel/actions/workflows/test.yml/badge.svg)](https://github.com/haristariq/kavel/actions/workflows/test.yml)
[![license: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)

**An efficiency-frontier coding-agent harness.** It optimizes **cost-per-solve**, not just pass
rate - spending deterministic harness-side compute (no-generation recon, an observation diet,
cache-stable prompting, a token governor) in place of model tokens. The goal: match heavier
harnesses' accuracy on a cheap open model at a fraction of the spend.

> Same model across all comparisons (no model advantage). Numbers below are frozen; every one is
> backed by a run ID and a table in [`report.md`](report.md). Honest limits are in
> [`report.md` §8](report.md) - read them.

## Headline results

**Polyglot/36 (DeepSeek V4 Flash, identical tasks, OpenRouter prices):**

| harness | pass | tok/solve | $/solve |
|---|---|---|---|
| **Kavel** | **100%** | **62,623** | $0.0032 |
| OpenCode | 100% | 115,868 | $0.0050 |
| Aider | 67% | 29,593 | $0.0037 |

**100% at 54% of OpenCode's tokens.** ([report.md §5](report.md))

**Terminal-Bench 2.0 / 32 (DeepSeek V4 Flash):** Kavel **15/32** at **$0.459** vs OpenCode **17/32**
at **$0.815** - **88% of OpenCode's solves at 56% of the cost** (6.37M vs 16.52M tokens), with **zero
external-memory affordance** (no STATE.md / todo scaffold in container runs). 27/31 commonly-scored
tasks have identical outcomes - consistent with a model/task ceiling rather than a harness difference (suggestive, not proof).

**Portability to the flagship reasoner (DeepSeek V4 Pro), zero retuning:** Kavel-Pro hit **36/36** on
Polyglot (matching Flash) and is **Pareto-dominant vs OpenCode-Pro** - pass parity at **$0.0221/solve
vs $0.0432/solve** (normalized to a common price; runs `pro-gate` / `oc-pro-gate`). ([report.md §6](report.md))

![Polyglot Pareto](assets/polyglot_pareto.png)
![TB2 Flash: 88% of solves at 56% of cost](assets/tb2_flash_pareto.png)

(All four launch charts in [`assets/`](assets/): Polyglot Pareto + pass@budget, TB2 Pareto + pass@budget.)

## Quick start

```bash
python -m venv .venv && . .venv/bin/activate
pip install -e ".[dev]"
echo "OPENROUTER_API_KEY=sk-or-..." > .env      # your OpenRouter key

# run the agent on one task (DeepSeek V4 Flash - the cheap subject model)
kavel run --task "fix the failing test" --workdir /path/to/repo \
    --model openrouter:deepseek/deepseek-v4-flash
```

(The reproduce/replay commands below assume that `.venv`. The Terminal-Bench path additionally needs
`pip install harbor` and Docker.)

### Reproduce the Polyglot result (~$0.15)

```bash
source .env && CARGO_BUILD_JOBS=2 CARGO_INCREMENTAL=0 PYTHONPATH=. \
.venv/bin/python -c "import yaml; from evals.aider_polyglot import run_polyglot; \
sub=yaml.safe_load(open('evals/polyglot_tasks.yaml'))['subset']; \
run_polyglot('openrouter:deepseek/deepseek-v4-flash', [(l,s) for l,ss in sub.items() for s in ss], tag='repro')"
```

### Verify at $0 (no API, no tokens)

```bash
pytest -q        # 48 passing - golden recordings replayed offline (tests/golden/)
```

Record-once / replay-forever lets you develop the harness against real trajectories at zero cost:
`KAVEL_RECORD=1 kavel run ...` then `kavel replay traces/recording.calls.jsonl --task "..."`.

## Architecture (one screen)

A lean ReAct loop with **4 tools** (`bash`, `read_file`, `edit_file`, `done`), a persistent shell, and
cache-stable prompting. An **executor abstraction** runs it either locally or inside a Terminal-Bench
container (where STATE.md/compaction are off - `supports_state=False`). Behavior is parameterized by
**`kavel.toml` (the genome)**; the code (`kavel/`) is machinery the harness never mutates.

- **Observation diet** - head/tail truncation with a paging affordance + type-aware digesters (pytest,
  listings, install logs) + jitter-normalized dedupe. (Receipt: a 393 KB observation → 3 KB.)
- **Cache-stable prompting** - prefix never varies; governor notes ride as user messages. 60.7%
  cache-hit ratio on TB2 → why the $ gap exceeds the token gap.
- **Execution-based done-gate** - re-runs the agent's cited test command; exit-0 bypasses the LLM
  checker. (Receipt: fixed a Go-thrash loop, −29% tok/solve, 94%→100% on Polyglot.)
- **Token governor** - a chess clock (nudge 50% / wrap-up 80% / hard stop), not a turn cap.
- **Vision-diet** - downscales images to a token budget, auto-detecting model modality.

Full loop diagram + component map: [`report.md` §2](report.md).

## What's built but not yet run publicly

The self-improvement **miner** (`miner/`: signatures → cluster → propose → Pareto-gated validate → PR)
is implemented but **has not been run on a public dataset** - no mined PR exists yet. Don't read the
code as a claim of autonomous self-improvement; that's roadmap ([`report.md` §9](report.md)).

## Honest limits

n = 32 (TB2) / 36 (Polyglot), **single seed**, **one model family** (DeepSeek V4). Not a leaderboard.
Token counts are cache-confounded across harnesses → we judge in **$/solve**. The 250k task cap is a
**bounded-cost design choice**, not an optimized value (it forfeits 3 capped Flash tasks). Public
benchmarks may be contaminated - within-model comparison reduces but does not fully eliminate this
(prompt/tool design can affect retrieval of memorized solutions). "Seeds" are run labels, not
API-level seeds. See [`report.md` §8](report.md) and the falsification graveyard in [§7](report.md)
(five ideas killed cheaply with receipts).

## Documents

- [`report.md`](report.md) - full campaign report (thesis, architecture, innovations, magic numbers, frozen results, graveyard, limits, reproduce).
- [`MISSION.md`](docs/MISSION.md) - the V4 Pro campaign spec of record.
- [`CAMPAIGN2.md`](CAMPAIGN2.md) - pre-registration for the next campaign (TB2-Pro).
- [`CREDITS.md`](CREDITS.md) - prior work this stands on.

## License

MIT - see [`LICENSE`](LICENSE).
