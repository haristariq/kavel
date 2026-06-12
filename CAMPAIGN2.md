# CAMPAIGN2.md - TB2-Pro Pre-Registration (committed BEFORE launch)

This document is committed **before** the campaign runs, so the protocol cannot be retrofitted to the
result. It pre-registers the one leg the V4 Pro campaign (see [`MISSION.md`](docs/MISSION.md),
[`report.md` §6](report.md)) could not afford under its $15 cap: **Terminal-Bench 2.0 / 32 on DeepSeek
V4 Pro, both harnesses.**

## Why it was deferred
The V4 Pro campaign passed G1 (Polyglot) - Kavel-Pro Pareto-dominant at $0.0221/solve vs $0.0432.
G2 (TB2/32) was **aborted-for-budget at protocol step 4**: the Step-0 pricing correction (the real
reachable v4-pro floor is ~2× the headline, 0.87/1.74/M) plus the 400k Pro governor cap project
TB2-both to **~$12-18**, which breaches the $15 campaign cap. Recorded honestly rather than forced.

## Pre-registered protocol
- **Budget: hard ledger cap $20.** On cap hit → STOP, record as-landed. Never switch models.
- **Scope:** TB2/32 (the frozen subset in `evals/tasks.yaml`), **both harnesses** (Kavel-Pro,
  OpenCode-Pro), **run ONCE each**. No re-runs except a single disclosed defect-correction
  (length-truncation / parse error / crash / governor miscount / tool-protocol failure) - and only
  with both run IDs published.
- **No tuning on TB2, ever.** The Pro genome is frozen as disclosed: 400k governor cap, 24k
  max_tokens, `provider:{sort:price}` - model-capacity parameters, not tuned values.
- **Judged in $/solve at a common normalized price** (0.87/1.74/M, cache 0.0725), the same metric as
  G1, to neutralize provider-routing asymmetry. Actual-billed reported alongside.
- **Success (G2):** pass within ±1 of OpenCode-Pro AND Kavel $/solve ≤ OpenCode-Pro.
- **Partial (still shippable):** parity at higher cost = "input-economy harness meets output-priced
  model," measured.

## Publish commitment
**Publish either way.** Held, inversion, or aborted-at-step-N - the result and a complete report
ship. A clean run with fewer solves IS the number (recorded as Kavel-Pro-TB2 v1); no silent
replacement, ever. All runs, including any invalidated one, appear with run IDs.

## Open hypothesis (to be tested, not assumed)
Pro is more capable than Flash and solved Polyglot/36 cleanly at fewer turns; it **may** hit the 400k
TB2 cap far less than Flash's 15/31, which would pull TB2-both back under budget. **Unverified** - the
campaign measures it, it is not a prediction baked into the plan.

_Pre-registered against genome **`v0.1.0`** (frozen `kavel.toml`, 250k Flash cap; Pro overrides 400k
cap / 24k max_tokens / price-sort routing as disclosed). TB2-Pro run IDs will be appended here when the
campaign executes - it has not run yet; that is the point of this file._

---

## Results (appended 2026-06-11, post-execution)

Executed 2026-06-11. **Both harnesses run once, no re-runs, no defect-corrections.** Genome frozen as
pre-registered. Run IDs: **`kavel-tb2-pro-v1`**, **`oc-tb2-pro-v1`** (under `traces/harbor-jobs/`).
Aggregated by `evals/tb2_pro_report.py`, validated against the published Kavel-Flash TB2 figure
(reproduces 6,372,535 tok / $0.4586 exactly).

| harness | solved | tok/solve | norm $/solve | actual $/solve | actual total |
|---|---|---|---|---|---|
| **Kavel-Pro** | **16/32** | 521,825 | **$0.2021** | $0.2021 | $3.23 |
| OpenCode-Pro | 17/32 | 574,843 | $0.2562 | $0.1171 | $1.99 |

**G2: HELD.** Pass within ±1 (16 vs 17) **and** Kavel normalized $/solve ≤ OpenCode-Pro
($0.2021 vs $0.2562, ~21% cheaper at a common price). Kavel also used fewer tokens per solve
(521,825 vs 574,843) on a far more cache-heavy profile (73% cache-reads / 15% fresh vs OpenCode's
58% / 37%) - fresh input is priced ~12x cache, which is the normalized-cost lever.

**Actual-billed inverts, by routing.** In real OpenRouter dollars on this run OpenCode-Pro was cheaper
($1.99 vs $3.23 total): Kavel's `sort:price` routing landed on the 0.87/1.74 floor (actual ≈ normalized),
while OpenCode billed at roughly half that, hitting a cheaper endpoint. This is exactly the
provider-routing asymmetry the normalized metric exists to neutralize - the token counts, which are
routing-independent, favor Kavel. Both numbers reported, neither suppressed.

**Errors (counted as not-solved, not retried):** Kavel-Pro 5 (4 `AgentTimeoutError`, 1 `JSONDecodeError`);
OpenCode-Pro 9 (8 `AgentTimeoutError`, 1 `NonZeroAgentExitCodeError`).

**Budget:** total actual spend **$5.22** ($3.23 + $1.99), well under the $20 cap - no cap hit. The
open hypothesis (Pro hits the 400k cap less than Flash, pulling cost under budget) was **partly borne
out**: cost came in below the projected $12-18, but Kavel-Pro still incurred 4 agent-timeouts, so the
thrash-to-budget failure mode persisted on the hardest tasks rather than disappearing.
