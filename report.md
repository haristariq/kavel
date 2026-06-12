# Kavel - Efficiency-Frontier Coding-Agent Harness - Campaign Report

> **HANDOFF (T7 branch): HELD.** V4 Pro **portability held and G1 PASSED**: Kavel-Pro matched
> Kavel-Flash at **36/36 (100%)** on Polyglot with **zero retuning**, and is **Pareto-dominant vs
> OpenCode-Pro** - pass parity (Δ=0) at **$0.0221/solve vs $0.0432/solve** (51% of OpenCode's
> normalized cost; runs `pro-gate` / `oc-pro-gate`). **G2 (TB2/32) is ABORTED-for-budget at PROTOCOL
> step 4**: the Step-0 pricing correction (real v4-pro floor is **2× the headline**, 0.87/1.74/M) plus
> the 400k Pro cap project TB2-both to ~$12-18, breaching the $15 campaign cap; it was not run, by rule.
> **Campaign spend: $1.56 of $15.** Flash (§5) FROZEN and untouched; no commits.
> Evidence rule: every claim carries a `file:line`, run ID, trace event, or `$` figure, or is labeled
> **UNVERIFIED**. Dollars first. Constants classed DERIVED / TRACE-CALIBRATED / ARBITRARY.

---

## 1. THESIS & HEADLINE

**Kavel is an efficiency-frontier coding-agent harness**: it optimizes *cost-per-solve* and
*context-per-solve*, not just pass rate, by spending harness-side deterministic compute
(recon, observation diet, cache-stable prompting, a token governor) in place of model tokens.
It runs a small, cheap open model and aims to match heavier harnesses' accuracy at a fraction
of the spend.

**The frozen Flash claim (same model - DeepSeek V4 Flash - across all harnesses):**
- **Polyglot/36: 100% pass at 54% of OpenCode's tokens** (Kavel 62,623 vs OpenCode 115,868 tok/solve; both 100%). Run `kavel-flash3`.
- **TB2/32: 88% of OpenCode's solves at 56% of the cost** (Kavel 15/32 @ $0.459 vs OpenCode 17/32 @ $0.815; 6.37M vs 16.52M tokens), **with zero external-memory affordance** - Kavel's container runs carry no STATE.md, no compaction, no todo scaffold (`evals/tb_agent.py:84` `supports_state = False`), while OpenCode carries a `todowrite` plan tool.

**Who it's for:** anyone running cheap/open models in an agent loop where the harness - not the
model - sets the cost, and where token/context budgets (rate limits, small windows, latency,
local inference) bind harder than raw capability.

---

## 2. ARCHITECTURE

### The loop, end to end
```
                          ┌─────────────── kavel.toml (GENOME: the only file the
                          │                self-improvement loop may mutate) ─────┐
                          ▼                                                        │
  task ──► RECON (no-generation digest) ──► system+user msgs (cache-stable prefix)    │
            recon.py                                                               │
              │                                                                    │
              ▼                                                                    │
   ┌──► MODEL.complete(messages, tools)  ◄── adapters/ (OpenRouter / OpenAI-compat │
   │        │   4 tools: bash, read_file, edit_file, done                          │
   │        ▼                                                                       │
   │    tool calls (sequential batch: agent.py:101 `for call in calls`)            │
   │        │                                                                       │
   │   EXECUTOR.run  ── LocalExecutor (host)  |  RemoteExecutor (Harbor container)  │
   │        │            executor.py             evals/tb_agent.py                  │
   │        ▼                                                                       │
   │    OBSERVATION DIET (truncate+digest+dedupe, paging affordance) diet.py        │
   │        │                                                                       │
   │   MIDDLEWARE: loop_breaker, retry_guard           GOVERNOR (chess clock)       │
   │        │       middleware/                          governor.py                │
   │        ▼                                                                       │
   └────  append to context ──► (repeat until `done` or governor exhausted) ────────┘
            │
            ▼
        DONE GATE (two-stage): verify_evidence re-runs the claimed command;
        exec_verified bypass skips the LLM checker on exit-0 test cmds.  checker.py
            │
            ▼
        TRACE (JSONL, cache-aware $ accounting) trace.py   ──►  final verdict
```

### Components
- **4 tools** (`kavel/tools/files.py:194+` TOOL_SPECS): `bash` (persistent session), `read_file` (line-capped; images→vision), `edit_file` (single str-replace), `done` (evidence-bearing). Multiple tool calls per model turn execute **sequentially** (`agent.py:101`).
- **Executor abstraction**: `LocalExecutor` (host, `supports_state=True`) vs `RemoteExecutor` (Harbor container, `tb_agent.py:84` `supports_state=False`). **Consequence**: in TB2 container runs, STATE.md/ledger/compaction are all gated off (`agent.py:66`, `agent.py:151`) → single growing context to the cap, no external memory. This is why the Flash TB2 result is "with zero memory affordance."
- **Context layer**: `recon.py` (no-generation digest - always active), `diet.py` (truncation + 3 digesters + dedupe - active for tool output), `ledger.py`/`compactor.py` (STATE.md compaction - active local, **inactive in containers**).
- **Governor** (`governor.py`): token "chess clock", tiers at 50%/80%, hard stop at cap.
- **Middleware**: `loop_breaker.py` (repeat ≥3 → redirect `:56`; no-progress every `no_progress_turns=8`), `retry_guard.py` (blocks exact failed-cmd retries), `checker.py` (two-stage done; `exec_verified` bypass `:105`).
- **Adapters** (`kavel/adapters/`): OpenRouter (price-sort routing, spend cap), OpenAI-compat base, Anthropic, **record/replay** (golden tests at $0).
- **Trace + cost** (`trace.py`): cache-aware 4-number accounting (fresh/cache-read/cache-write/output) + reasoning breakout; `PRICING_TABLE` priced at OpenRouter rates.
- **Genome vs machinery**: `kavel.toml` = genome (budget caps, diet sizes, thresholds - *may* mutate via the miner). Everything in `kavel/` = machinery (never mutated by the loop).
- **CLI** (`cli.py`): `run|bench|mine|propose|validate|audit|report|replay`.
- **Miner** (`miner/`): signatures→cluster→propose→validate, Pareto-gated, opens PRs. **Built, NOT yet publicly run** - no mined PR exists yet.
- **Evals**: Polyglot (`evals/aider_polyglot.py`, grades against **pristine tests restored after the agent** - tamper-proof), SanityHarness (`/tmp/SanityHarness`, Docker, hidden tests), TB2/Harbor (`evals/tb_agent.py`).

---

## 3. INNOVATIONS (mechanism + receipt)

1. **Execution-based verification** (`checker.py` `verify_evidence`, `exec_verified`): a done-claim
   whose test command exits 0 is accepted objectively, bypassing the subjective LLM checker.
   **Receipt:** diagnosed the "Go-thrash" - exact-substring done-matching bounced on volatile
   `go test` output (tabs/timings/`(cached)`), causing 20-37-turn loops. Fix took Polyglot **94%→100%**
   and **−29% tok/solve** (88,424→62,623), Go tokens −50%.
2. **Evidence-gated done + done-loop abort** (`agent.py:31` `MAX_DONE_REJECTS=6`, `:176`): a real run
   burned the full 250k on **31 consecutive malformed done calls**; the abort caps that to 6.
3. **Observation diet with paging affordance** (`diet.py:111` `_truncate`): oversized output → head 60 +
   tail 20 + an actionable elision marker (sed/grep range), so the model pages instead of re-running.
   **Receipt:** `dna-insert` bash obs **393,259 chars → 3,164 sent** (trace `cmd`-instrumented).
4. **No-generation recon** (`recon.py`): deterministic depth-2 digest before the first model call.
5. **Jitter-normalized dedupe** (`diet.py:29` `content_hash`): normalizes timings/addrs/timestamps so
   re-run identical output deduplicates ("output identical to turn N").
6. **Cache-stable prompting**: governor notes go in user-role messages, never the system prefix, so the
   cache prefix never shifts. **Receipt:** 60.7% cache-hit ratio on Flash TB2 (3.30M cached / 5.43M input).
   This is **why the $ gap exceeds the token gap** - cached input bills ~0.2× fresh.
7. **Chess-clock governor** (`governor.py`): meters tokens not turns; graduated pressure (50%/80%).
8. **Vision-diet** (`files.py` `prepare_image`): downscales images to a token budget; auto-detects model
   modality (`openrouter.py supports_vision`) so text-only models never get image input.
9. **Replay/golden tests**: **48 passing at $0** (scripted adapter, no API).
10. **Instrumentation trio** (this campaign): tool-event `cmd` (`trace.py` `tool(...)`), `reasoning`
    breakout (E11a), v4-pro cache-mult fix (E13). Behavior-neutral; made the trace minable.

---

## 4. MAGIC NUMBERS

| value | key / file:line | rationale | class |
|---|---|---|---|
| 250,000 task cap | `kavel.toml:12`, `harness.py:24` | bounded worst-case $/task; the value = the observed 31-bad-done death-loop burn. **Capped 15/31 Flash TB2 tasks** - a bounded-cost *design choice*, not an optimized value. | ARBITRARY / design-choice |
| 50% / 80% tiers | `kavel.toml:13-14` | chess-clock nudge/wrapup fractions | ARBITRARY DEFAULT |
| 400,000 Pro cap | `governor.py` (`KAVEL_MAX_TASK_TOKENS`) | output ≈15% of Flash tokens × 4.4 verbosity ≈ 1.5× total ≈ 375k → round 400k | DERIVED (math shown) |
| 24,576 max_tokens | `KAVEL_MAX_TOKENS` | Pro smoke peak single output = 11,119 (< half); 24k = ~2× headroom, 0 truncations | TRACE-CALIBRATED (pro-smoke) |
| 200-line read cap | `files.py:19` | per-call read budget | ARBITRARY DEFAULT |
| 400-line full-read reject | `files.py:20` | forces ranged reads on big files | ARBITRARY DEFAULT |
| 60 / 20 head/tail | `harness.py:38-39` | diet truncation window | ARBITRARY DEFAULT |
| 6,000 max_obs_chars | `harness.py:37` | per-observation ceiling before diet | ARBITRARY DEFAULT |
| 6,000 recon cap | `harness.py:33` | recon digest ceiling (~1.5k tok) | ARBITRARY DEFAULT |
| 120s bash timeout | `bash.py:21` | per-command hang guard | ARBITRARY DEFAULT |
| MAX_DONE_REJECTS=6 | `agent.py:31` | abort the death-loop (receipt: 31 bad dones / 250k) | ARBITRARY value, trace-motivated |
| checker_max_retries=1 | `harness.py:53` | one checker feedback round | ARBITRARY DEFAULT |
| loop_breaker_window=5, repeat≥3, no_progress_turns=8 | `harness.py:51-52`, `loop_breaker.py:56` | repeat/no-progress detection | ARBITRARY DEFAULTS |
| v4-pro price 0.87/1.74/M, cache 0.0833× | `trace.py` PRICING_TABLE | **measured** reachable floor (price-sorted; headline 0.435/0.87 is unroutable) | TRACE-CALIBRATED (endpoints API) |

**Honest note:** most diet/middleware constants are **untuned defaults**, not optimized values. The
project's edge comes from the *mechanisms*, not from tuned magic numbers.

---

## 5. FROZEN RESULTS (FLASH) - final, no re-runs since `kavel-tb2-flash-v3`

### Polyglot/36 (DeepSeek V4 Flash, identical tasks, OpenRouter prices)
| harness | pass | tok/solve | $/solve | total $ | run |
|---|---|---|---|---|---|
| **Kavel (post-fix)** | **100%** | **62,623** | $0.0032 | $0.114 | `kavel-flash3` |
| Kavel (pre-fix) | 94% | 88,424 | $0.0043 | $0.145 | `kavel-flash` |
| Aider | 67% | 29,593 | $0.0037 | $0.089 | quits at 2-try cap |
| OpenCode | 100% | 115,868 | $0.0050 | $0.180 | - |
- Commonly-solved median tokens (quit-confound-immune): Kavel 36.5k, Aider 12.4k, OpenCode 76.8k.

### SanityHarness (Hard→Expert, Docker, hidden tests)
| | pass | weighted |
|---|---|---|
| Kavel | 12/16 (75%) | 74.6% |
| OpenCode | 11/16 (69%) | 68.6% |
- Go & Rust failures **identical** between harnesses → model-ceiling, not harness.

### TB2/32 (DeepSeek V4 Flash) - runs `kavel-tb2-flash-v3`, `oc-tb2-flash-v3`+`v3b`
| | pass | suite tokens | suite $ |
|---|---|---|---|
| **Kavel** | **15/32 (47%)** | 6.37M | **$0.459** |
| OpenCode | 17/32 (53%) | 16.52M | $0.815 |
- **1 of Kavel's 32 returned no Harbor reward** (`RewardFileNotFoundError` - infra, not a model failure); counted unsolved in 15/32 but excluded from the agreement denominator (31 commonly-scored).
- **Outcome agreement: 27/31 (87%)** - consistent with a model/task ceiling, not proof the harness is irrelevant.
- **4 differing tasks:** extract-elf (Kavel✓/OC✗); financial-document-processor, fix-code-vulnerability, schemelike-metacircular-eval (Kavel✗/OC✓ - **all 3 Kavel capped at 250k**: 253k/250k/264k).
- **88% of OpenCode's solves at 56% of the cost.** OpenCode's 2 extra solves cost 1.8× the money (schemelike alone = 1.8M tokens; sqlite 824k).

**FREEZE:** Flash genome = working tree minus this campaign's instrumentation + env-gated-off features.
No Flash re-runs since `kavel-tb2-flash-v3` (Harbor mean 0.469, 1h25m). _Note: the public history is
squashed at `v0.1.0` for the privacy/bloat purge (see `docs/PUBLISH_CHECK.md`); any bare commit SHAs in
this report are internal pre-squash references and won't resolve on GitHub - the run tags above are
the stable identifiers._

---

## 6. V4 PRO RESULTS - BRANCH: HELD (G1 passed; G2 aborted-for-budget)

**Steps 0-1 PASSED.**
- **Step 0 (sanity) ✓** - `completion_tokens=90, reasoning_tokens=45` → reasoning ⊆ completion (accounting correct; governor counts & prices it). Reasoning breakout lands (E11a, `trace.py`). Peak Flash live context **132,394** × 1.5 = 198,591 ≪ Pro window **1,048,576**.
- **Step 0 pricing catch (measured)** - headline v4-pro 0.435/0.870 is **NOT routable** for our account ("no endpoints matching data policy"); price-sorted floor is **0.87/1.74/M** (Baidu/StreamLake). Pinned `provider:{sort:price}` (`openrouter.py`); default routing bills **3.4×** (DigitalOcean 1.48/2.96). **Routing asymmetry:** OpenCode reaches DeepSeek-first-party at **0.435/M** (it allows data collection); Kavel's privacy-preserving route doesn't → **G1 is judged at a COMMON normalized price (both tokens × 0.87/1.74)** to isolate harness efficiency from routing luck; actual-billed reported too.
- **Step 1 (smoke) ✓** - 3/3 python solved; **0 truncations** (max single output 11,119 < 24,576); **84% of output is reasoning** (first reasoning-visible dataset). $0.074.

### Step 2 - PORTABILITY: Kavel-Pro Polyglot/36 = **36/36 (100%)** - HELD ✓ (run tag `pro-gate`)
| language | solved | median tok/solve | reasoning% | actual $ (@0.87/1.74) |
|---|---|---|---|---|
| python | 12/12 | 27,017 | 63% | $0.214 |
| go | 12/12 | 26,297 | 70% | $0.257 |
| rust | 12/12 | 43,374 | 70% | $0.326 |
| **total** | **36/36** | **51,956 (mean)** | ~67% | **$0.796** |

(Per-language figures are medians; the total is the mean across all 36 - comparable to Flash's mean 62,623.)

**Portability holds with ZERO retuning** - Kavel-Pro matches the frozen Kavel-Flash 100% on the
identical 36 exercises, at **51,956 tok/solve (LOWER than Flash's 62,623)** despite 67% reasoning
overhead (Pro solves in fewer turns). The "did you just tune for one model?" question is answered: no.

### Step 2 - TIER-2: OpenCode-Pro Polyglot/36 (run tag `oc-pro-gate`)
| language | solved | median tok/solve | actual $ (@0.435 route) |
|---|---|---|---|
| python | 12/12 | 71,713 | $0.195 |
| go | 12/12 | 73,856 | $0.233 |
| rust | 12/12 | 103,822 | $0.263 |
| **total** | **36/36** | **110,904 (mean)** | **$0.691** |

### G1 VERDICT - **PASS (HELD)** - judged in $/solve at a COMMON normalized price (0.87/1.74/M, cache 0.0725)
| | pass | norm $/solve | actual $/solve |
|---|---|---|---|
| **Kavel-Pro** | 36/36 | **$0.0221** | $0.0221 (@0.87 route) |
| OpenCode-Pro | 36/36 | $0.0432 | $0.0192 (@0.435 route) |

- **Δpass = 0 (parity ✓)** AND **Kavel $0.0221 ≤ OpenCode $0.0432 ✓** → **G1 PASS.**
- Kavel-Pro is **Pareto-dominant**: same accuracy at **51% of OpenCode's normalized $/solve** (it uses
  ~0.47× OpenCode's tokens - 52k vs 111k/solve).
- **Routing-asymmetry honesty:** OpenCode's *actual* bill is lower ($0.0192) only because it reaches
  DeepSeek-first-party at 0.435/M (data-collection route) while Kavel's privacy-preserving price-sort pays
  0.87/M. The normalized metric (both tokens × the same 0.87/1.74) is the fair harness comparison; the
  normalizer had a fresh-vs-cache bug (zeroed OpenCode's 1.17M fresh input) caught and fixed via
  reconciliation against the billed $0.691 - corrected before this verdict. Data: `assets/pro_results.json`.

### G2 (TB2/32) - **ABORTED-for-budget at PROTOCOL step 4** (per docs/MISSION.md budget/exit)
- **Projection (real pricing):** Kavel-Pro TB2/32 ≈ $9-13 (lower bound $9.3 at 0.87/1.74; inflated by the
  400k Pro cap on cap-hitters) + OpenCode-Pro TB2/32 ≈ $3-5 → **TB2-both ≈ $12-18** vs **$13.4 remaining**.
- High-probability breach of the $15 cap; the Pro cap-hit rate on TB2 is unknown (could be lower than Flash's
  15/31, since Pro is more capable - but unverified). Per "on cap-risk → STOP, record as-landed," **not run.**
- This is a **valid mission outcome** (docs/MISSION.md: "aborted at step N → REPORT"). The G1 result stands as the
  primary, fully-evaluated Pro finding.

### V4 PRO FREEZE
- **Runs:** Kavel-Pro `pro-gate` (Polyglot/36, 36/36); OpenCode-Pro `oc-pro-gate` (36/36); smoke `pro-smoke`.
- **Genome:** Flash genome (`kavel.toml` 250k cap, tag `v0.1.0`) + **disclosed Pro model-capacity
  parameters via env**: `KAVEL_MAX_TASK_TOKENS=400000`, `KAVEL_MAX_TOKENS=24576`, `provider:{sort:price}`,
  `KAVEL_SPEND_CAP` armed. No tuning occurred (G1 held at step 2 → step 3 skipped). No defect re-runs.
- **No commits.** Pro numbers close here.

---

## 7. GRAVEYARD & METHOD - 5 falsifications (idea | claim | kill | $)

1. **Portfolio allocator** (fold doomed tasks, reallocate budget) | "beat OpenCode at Kavel's spend" | no thrash tail to reclaim (18,059 tok across 16 fails); fold signal fires on 81% of fails **but 60% of winners** → kills winners | ~$0 (offline replay).
2. **Hedge/fork via re-roll** (path-lottery) | "a fresh draw cracks path-doomed tasks" | **0/6 draws** solved financial-doc/schemelike; gap is harness-shape not draw-variance | ~$0.40.
3. **Earned-full-read** (lift read cap on locus) | "schemelike fails from read-fragmentation" | **0/2 + context-explosion hang** at turn 13; whole-file reads changed nothing but cost | ~$0.40.
4. **Affordance inventory** (PATH-scan in recon) | "directed OCR opener wins financial-doc" | **0/4**; OCR tools aren't pre-installed so the scan can't surface them - wrong task | ~$0.30.
5. **Plan instruction** (write PLAN.md first) | "on-rails planning lifts hard tasks" | helps (2/7 financial-doc vs 0/6) **but regresses 2/6 solved tasks** → net-negative; instrumentation disproved the stated "directed-opener" mechanism (the solved draw did *not* OCR-early) | ~$0.50.

**Method:** trace-derived scoreboard beats theory-derived priority lists (3× this campaign a probe
reordered a theory list). Discipline: **pre-register decision rule → cheapest kill → env-gate the dead**
(every killed feature ships env-gated **off**, behavior-neutral). Freeze rationale: numbers close at a
declared genome so claims can't drift. Standing loop = docs/MISSION.md §IMPROVEMENT PROGRAM.

---

## 8. LIMITS
- n = 32 (TB2) / 36 (Polyglot), **single seed**, **one model family** (DeepSeek V4). Not a leaderboard.
- **"seeds" are run labels, not API-level seeds** - no temperature/seed control is passed to the model, so repeated "seeds" are not controlled repeated trials. Confidence intervals require real paired repeats (roadmap).
- **Public-benchmark contamination**: possible. Within-model harness-vs-harness comparison *reduces* the effect (both harnesses see the same data) but is **not fully immune** - prompt and tool design can change whether a memorized solution is retrieved.
- **Cap is a design choice**, not an optimized value - it forfeits solves (3 capped Flash tasks) for bounded cost.
- **Token counts are cache-confounded** across harnesses → we judge in **$/solve**.
- **Plan-instruction trade** (helps hard / breaks easy; stated mechanism disproven by instrumentation) is an **open question**, not a shipped feature.
- Cross-harness OpenCode cost is **not** protected by Kavel's spend ledger (it bills OpenRouter directly) - tracked manually against the $15 campaign cap.

---

## 9. ROADMAP (one line each + why deferred)
- **Post-edit diagnostics** (syntax/compile check after edit) - not binding in any loss this campaign; for the edit-thrash class.
- **Delete-guard** (protect required artifacts from `rm`) - no incident yet; Self-Harness rm-deliverable risk.
- **Conditional planning A/B** - plan helps hard / breaks easy; needs a controlled large A/B (freeze forbids tonight).
- **Container STATE.md** - would give TB2 the memory affordance OpenCode has; scoped, untested.
- **Multi-edit** (batch replacements per call) - minor token win.
- **grep digester** - no dedicated digester today; large greps fall to head/tail truncation.
- **Miner's first public PR** - loop built, never publicly run.
- **SWE-bench slice** - canonical cost board; heavier Docker.

_From the external review (deferred, not rushed):_
- **Harbor reward reconciliation** - record Harbor's actual grade back into the Kavel trace post-run (today the trace holds Kavel's internal `done` verdict; 5/31 disagree, so those traces are unsafe miner training data until reconciled).
- **Miner redesign on verified outcomes** - rebuild the miner around externally-graded labels + real token attribution with paired baseline/candidate samples; complete one pre-registered cycle (held-out improvement or documented rejection).
- **Controlled repeats + multiple models** - real paired trials with confidence intervals and significance tests, across >1 model family.
- **Lifecycle hardening** - process-group cancellation (shell timeout kills only the parent today), adapter cleanup, atomic spend ledger, config-hashed cache identity, exception-safe trace finalization.

---

## 10. REPRODUCE
```bash
# Polyglot (Kavel, Flash) - expected ~$0.15, 36 exercises
source .env && CARGO_BUILD_JOBS=2 CARGO_INCREMENTAL=0 PYTHONPATH=. \
.venv/bin/python -c "import yaml; from evals.aider_polyglot import run_polyglot; \
sub=yaml.safe_load(open('evals/polyglot_tasks.yaml'))['subset']; \
run_polyglot('openrouter:deepseek/deepseek-v4-flash', [(l,s) for l,ss in sub.items() for s in ss], tag='repro')"

# Pro Polyglot - same, model openrouter:deepseek/deepseek-v4-pro,
#   env KAVEL_MAX_TOKENS=24576 KAVEL_MAX_TASK_TOKENS=400000 KAVEL_SPEND_CAP=15

# TB2 (Kavel) - Harbor, Docker; ./evals/run_tb2.sh <job-name>

# $0 verification - replay golden traces (no API):
.venv/bin/python -m pytest -q     # 48 passing, scripted adapter, zero tokens
```

---
_Report complete. Flash results (§5) frozen at `kavel-tb2-flash-v3`; V4 Pro results (§6) frozen at
runs `pro-gate` / `oc-pro-gate`. Charts: `assets/`. Results JSON: `assets/pro_results.json`.
Next campaign (TB2-Pro) pre-registered in `CAMPAIGN2.md`._
