# PUBLISH_CHECK.md - publish-readiness audit (evidence per item)

Audit of the rewritten repo (`main` @ `v0.1.0`), verified on a fresh clone. **Human flips
visibility / pushes - this tool did neither.** Backup of the pre-rewrite history:
`../../kavel-backup.bundle` (151 MB, includes the old `.venv-aider` bloat).

## DONE conditions

| # | condition | result | evidence |
|---|---|---|---|
| (a) | no `.venv*`/`.pyc`/`__pycache__`/`.DS_Store` tracked | **PASS** | `git ls-files \| grep -E '.venv\|__pycache__\|.pyc$\|.DS_Store'` → empty; 85 tracked files total |
| (a) | largest history blob < 5 MB | **PASS** | largest blob = `assets/polyglot_pareto.png` **40,539 B**; repo pack **246 KiB** (was 144 MiB) |
| (b) | secret grep over full history = 0 | **PASS** | `git grep -iE 'sk-…\|OPENROUTER_API_KEY=…\|Bearer …\|phc_…' $(git rev-list --all)` → **0 hits** |
| (b) | `.env` never in history | **PASS** | `git rev-list --all --objects \| grep '.env$'` → **0**; `.env` on disk + gitignored (local dev intact) |
| (b) | no personal absolute paths tracked | **PASS** | `git grep -l '/Users/<user>' $(git rev-list --all)` → **0 hits** |
| (c) | LICENSE present (MIT) | **PASS** | `LICENSE` head: `MIT License` |
| (c) | clean-venv `pip install -e .` + `pytest` 48/48 at $0 | **PASS** | fresh clone → `python -m venv` → `pip install -e ".[dev]"` → `pytest` = **48 passed** (no `.env`, no API) |
| (d) | README numbers == report.md | **PASS** | cross-check: 62,623 / 115,868 / 15-32 / 17-32 / 0.459 / 0.815 / 0.0221 / 0.0432 / 88% / 56% all present in both |
| (d) | stale report.md footer gone; median/mean label fixed | **PASS** | footer rewritten; Kavel-Pro & OpenCode-Pro totals labeled `(mean)` + per-language note added |
| (e) | CAMPAIGN2.md + assets/ committed | **PASS** | commit `V4 campaign…` contains `CAMPAIGN2.md`, `assets/*.png` (4 charts) + `assets/pro_results.json` |
| (f) | tag `v0.1.0` exists on clean HEAD | **PASS** | `git tag` → `v0.1.0`; 4 ordered commits, none containing `.venv-aider` |
| (g) | this file | **PASS** | you're reading it |

## History surgery - method note
The mission suggested `git filter-repo --path .venv-aider --invert-paths`. With 19 uncommitted
campaign files in the tree and `filter-repo` not installed, I used the **equivalent, lower-risk
method**: a fresh orphan history (`.venv-aider`/`.venv`/`traces`/`.env` are gitignored, so they never
enter the new commits), then `git gc --prune=now` to drop the orphaned bloat blobs. Outcome is
stronger than a path-filter (no bloat or secret anywhere in the new history) and the old history is
preserved in the backup bundle. The first orphan attempt left `.venv-aider` tracked (a `git rm
--cached` that didn't clear the index); caught by post-rewrite verification, redone with an explicit
`index files after clear: 0` check before committing.

## Claims-vs-reality fixes made
- **README** fully rewritten: removed a stale "24/24, TPS 21,916, 2 seeds" table that contradicted the
  frozen results; all numbers now equal `report.md`; quickstart switched to DeepSeek + a real `.env`
  line; added the ~$0.15 Polyglot repro and the $0 replay command; added the 4 charts and an honest
  limits section; marked the miner **built-but-not-yet-run** (matches `report.md` §2/§9).
- **report.md**: stale footer removed; Kavel-Pro/OpenCode-Pro table totals relabeled mean; the
  referenced results JSON copied to the tracked `assets/pro_results.json` and the path updated.
- `pyproject.toml` deps (`httpx`, `pydantic`) match the README architecture claim. ✓

## Deliberate keeps (not cruft - listed with reasons)
- **Killed features stay, env-gated OFF** (they're evidence, documented in `report.md` §7): plan
  instruction (`KAVEL_PLAN`), affordance recon (`KAVEL_AFFORDANCE`), full-read probe
  (`KAVEL_PROBE_FULLREAD`) - all default-off, behavior-neutral.
- **`evals/final_report.py` and `evals/polyglot_compare.py`** kept: eval/reporting tooling, not dead
  code; superseded for the Pro campaign by `evals/pro_report.py` but still valid for Flash tables.
- **`cli.py` `print()` calls** kept: they are the CLI's user-facing output, not debug prints.
- **`context.md`** intentionally **gitignored** (private working-context handoff, not for publication).
- **Miner code** kept though never publicly run - disclosed as roadmap in README + `report.md`.
- **Excluded from publication** (gitignored, never in new history): `CLAUDE.md` (agent dev-guidelines),
  `Kavel_implementation.md` (the original plan - would be mock-worthy if published, it predates the
  honest frozen results), `demo/` (scratch). Present on disk for local use; safe from `git add -A`.

## Not done by this tool (human actions)
- `git push` / setting the repo public - **deliberately not performed.**
- Pushing the tag to a remote - none configured.
