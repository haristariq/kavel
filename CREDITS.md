# CREDITS

Kavel stands on a lot of other people's work. This community rewards credit and punishes
overclaiming - if you find an overclaim anywhere in this repo, open an issue.

## Research this builds on
- **Self-Harness** - mining failure patterns from agent traces to propose model-specific harness
  edits, regression-gated on pass rate. Kavel's miner and its trace-derived discipline descend
  directly from this; Kavel adds *token-waste* mining and a cost-per-solve acceptance gate.
- **Meta-Harness** - treating the harness itself as the optimization target. Kavel's genome/machinery
  split (only `kavel.toml` may mutate) is this idea, bounded and auditable.
- **Code-as-Agent-Harness** - verification by *execution*, not by matching predicted text. This is the
  basis of Kavel's execution-based done-gate (`exec_verified`), which fixed the Go-thrash loop.
- **Loop-engineering / agentic-harness-engineering** literature - observability-driven harness
  evolution; the practice of reading traces before changing anything.

## Tools and harnesses compared against / built on
- **Aider** (Aider-AI) - the Polyglot benchmark and the diff-edit reference harness; one of the three
  harnesses in the Flash comparison.
- **OpenCode** (SST) - the primary harness Kavel is measured against, on the identical model and
  tasks. A strong, mature harness; where Kavel loses, it's recorded honestly.
- **Terminal-Bench 2.0 / Harbor** - the agentic terminal benchmark and its runner; Kavel integrates
  as a Harbor `BaseAgent`.
- **SanityHarness** (lemon07r) - the Hard→Expert Docker benchmark used as a second independent check.
- **OpenRouter** - model routing and the live pricing this campaign is costed against.
- **DeepSeek** - the V4 Flash / V4 Pro models that are the subject of every measurement here.

## Honesty note
Every number in this repo is tied to a run ID and a trace. Five proposed ideas were falsified during
the campaign and are documented in [`report.md` §7](report.md) with their kill evidence, because the
failures are as much the contribution as the wins.
