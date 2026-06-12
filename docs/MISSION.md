# MISSION.md - Kavel V4 Pro Campaign (spec of record)

## MISSION
Establish Kavel as Pareto-dominant or Pareto-equal vs OpenCode at the V4 Pro
tier on Polyglot + TB2, judged in $/solve at OpenRouter prices. Tokens are
secondary (cross-harness token counts are cache-confounded). Flash results
are FROZEN at kavel-tb2-flash-v3 and are not part of this campaign.

## SUCCESS
- G1 Polyglot/36: pass parity (Δ ≤ 1 task) AND $/solve ≤ OpenCode-Pro.
- G2 TB2/32: pass within ±1 of OpenCode-Pro AND total $ ≤ OpenCode-Pro.
- Partial success (still shippable): parity at higher cost - "input-economy
  harness meets output-priced model," measured.
- Mission failure WITH a complete report.md is a valid goal completion.

## PROTOCOL (gated, in order)
0. Sanity ($0.01): one Pro call. Assert completion_tokens ≈ visible +
   reasoning; confirm the reasoning breakout lands in the trace. Set
   KAVEL_MAX_TOKENS=24576; Pro genome cap 400k. Verify peak live context
   (largest llm event's fresh+cache_read across Flash traces) × 1.5 fits
   Pro's window - compaction is OFF in containers; no relief valve.
   STOP on failure.
1. Smoke: 3 tasks. Watch finish_reason=length and cost/turn. STOP on anomaly.
2. Zero-retune Polyglot/36, BOTH harnesses (~$2). Record as the PORTABILITY
   result before any tuning occurs.
3. Only if cost inverted at step 2: declared Pro profile - genome values
   ONLY (obs caps up, batched tool calls encouraged, reasoning_effort
   medium/low, terser instructions). Tune on smoke + Polyglot only.
   Max 3 iterations. Floor: Polyglot pass rate must not drop.
4. TB2/32, BOTH harnesses, ONCE, final profile (~$8). Never tune on TB2.
5. FREEZE V4 PRO: declare run IDs + genome SHA + profile disclosure
   (400k cap, 24k max_tokens = model-capacity parameters). Pro numbers
   close when step 4 - or the abort - completes.

## BUDGET & EXIT
- Hard ledger cap: $15 total ($12 plan + $3 retry contingency).
- On cap hit OR gate failure OR sanity failure: STOP. Never switch models.
  Never touch Flash (frozen, already at goal). Record the Pro outcome
  as-it-landed - held / inversion / aborted at step N - then REPORT.
- No git commits (standing rule). Working tree only.

## IF KAVEL-PRO UNDERPERFORMS (TB2 worse than OpenCode-Pro)
TRIAGE.
- Classify every failure from traces:
  DEFECT = measurement-invalidating: finish_reason=length truncation,
  adapter/reasoning parse error, crash, governor miscount, tool-protocol
  failure.
  RESULT = clean run; the task was simply not solved.
- DEFECT path: fix, re-run TB2 ONCE (Kavel only; OpenCode's number stands),
  document "run 1 invalidated by <defect>; corrected run 2" with BOTH run
  IDs in report.md. Maximum one corrected re-run, budget permitting.
- RESULT path: that IS the number. Record as Kavel-Pro v1, branch (b).
  No re-runs, no tuning tonight.
All runs, including invalidated ones, appear in report.md with run IDs.
No silent replacement, ever.

## IMPROVEMENT PROGRAM (own budget)
The standing loop for making the harness better with honest numbers:
1. MINE: cluster failure traces (TB2-32 + Polyglot-Pro) into named failure
   mechanisms with trace receipts. No fixes from vibes.
2. SEARCH: web/literature search permitted ONLY against a diagnosed
   mechanism ("known solutions to X") - never as open idea generation.
3. FIX: minimal genome-or-machinery change + audit record (mechanism
   targeted, surface edited, expected effect, regression risk).
4. VALIDATE: must improve or hold on evals that did NOT motivate the fix
   (Polyglot / SanityHarness / local suite), zero regressions.
5. CONFIRM ONCE on a FRESH slice from the unused TB2 pool (~57 tasks never
   run by either harness). That number is v2.
6. PUBLISH v2 alongside v1. v1 is never edited. Repeat indefinitely.
Reclassification: the current TB2-32 set is DEV (held-in) for all future
work; fresh slices report. OpenCode re-runs only when a fresh slice or a
new tier needs its baseline.

## DELIVERABLE: report.md (repo root) - required on EVERY branch
Rules: every claim carries evidence (file:line, run ID, trace event, or $
figure) or is labeled UNVERIFIED. Dollars first, tokens second. Arbitrary
constants labeled ARBITRARY - never retrofit principled stories onto
guesses. Sections sized to lift directly into README/blog.

1. THESIS & HEADLINE - what Kavel is; the frozen claim (100% Polyglot @ 54%
   of OpenCode's tokens; 88% of OpenCode's TB2 solves @ 56% of cost, same
   model, zero external memory affordance); who it's for.
2. ARCHITECTURE - loop end-to-end: 4 tools; executor abstraction (Local /
   Harbor Remote; supports_state=False and its consequence); context layer
   (recon, diet + digesters, dedupe, ledger, compactor - where each is
   active vs inactive); governor; middleware (loop_breaker, retry_guard,
   two-stage checker with exec_verified bypass); adapters incl.
   record/replay; trace + cache-aware cost accounting; genome vs machinery
   (what may mutate vs what never does); CLI; miner (built, NOT yet
   publicly run - say so); evals (Polyglot pristine-test restore,
   SanityHarness, TB2/Harbor). One ASCII diagram.
3. INNOVATIONS - each with mechanism + receipt: exec-verification (the
   Go-thrash story; −29% tok/solve, 94%→100%); evidence-gated done +
   done-loop abort (MAX_DONE_REJECTS=6; the 31-bad-done 250k death-loop
   receipt); observation diet with paging affordance (393KB→3KB example);
   no-generation recon; dedupe; cache-stable prompting (60.7% hit ratio → why
   the $ gap exceeds the token gap); chess-clock governor; vision-diet;
   replay/golden tests (48 passing at $0); instrumentation trio.
4. MAGIC NUMBERS - table: value | genome key or file:line | rationale |
   class ∈ {DERIVED (show math), TRACE-CALIBRATED (show run), ARBITRARY
   DEFAULT (say so)}. Minimum set: 250k cap (recover the actual original
   rationale; note it capped 15/31 Flash tasks - a bounded-cost design
   choice, not an optimized value); 50%/80% governor tiers; 400k Pro cap
   (headroom math: output ≈15% of tokens × 4.4 ≈ 1.5× total ≈ 375k → 400k);
   24k max_tokens; 200-line read cap; 400-line full-read reject; 60/20
   head/tail; max_obs_chars; 6000-char recon cap; 120s bash timeout;
   MAX_DONE_REJECTS=6; checker_max_retries=1; dedupe window; loop-breaker
   thresholds.
5. FROZEN RESULTS (FLASH) - Polyglot table (Kavel pre/post-fix, Aider,
   OpenCode); SanityHarness; TB2/32 incl. the 4 differing tasks + 87%
   outcome agreement; fair-metric medians on commonly-solved; $ totals.
   State the freeze: run IDs, genome SHA, "no re-runs since."
6. V4 PRO RESULTS - whichever branch landed: (a) portability held - tables
   + zero-retune note; (b) inversion / underperformance - measured numbers,
   output-economy explanation, profile iterations disclosed, defect re-run
   disclosure if any; (c) aborted - at which gate and why. Declare the Pro
   freeze.
7. GRAVEYARD & METHOD - the 5 falsifications (idea, claim, kill evidence,
   $); the trace-derived vs theory-derived scoreboard; probe discipline
   (pre-register → cheapest kill → env-gate the dead); freeze rationale;
   pointer to IMPROVEMENT PROGRAM as the standing loop.
8. LIMITS - n=32/36, single seed, one model family; public-benchmark
   contamination note (within-model comparisons immune); cap-as-design-
   choice; token confounds; plan-instruction trade (helps hard / breaks
   easy; stated mechanism disproven by instrumentation) as open question.
9. ROADMAP - post-edit diagnostics, delete-guard, conditional planning A/B,
   container STATE.md, multi-edit, grep digester, miner's first public PR,
   SWE-bench slice. One line each + why deferred.
10. REPRODUCE - exact commands + expected $ for Polyglot (~$0.15) and TB2;
    replay-mode instructions for $0 verification.

## MORNING HANDOFF
results JSON; regenerated charts (Pareto + pass@budget); a one-paragraph
summary at the TOP of report.md naming which T7 thread branch applies
(held / inversion / aborted).
