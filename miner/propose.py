"""Bounded edit proposer (§6.3).

Coach mode (default): renders the evidence bundle as a prompt for an
interactive Claude Code session on the Max plan - zero marginal API cost.
Self mode (--self): the subject model proposes its own fixes on the same
bundle, the ablation that keeps the research framing honest.

Either way the output is K=3 candidate genomes, each a full kavel.toml
variant plus an audit record: targeted cluster, edited surface, expected
effect, regression risk. Constraints mirror Self-Harness: one mechanism
per edit, minimal diff, no architecture rewrites. The validator is
model-free, so accepted edits are justified by measured deltas, not by
the proposer's authority.
"""

from __future__ import annotations

import json
import re
import tomllib
from pathlib import Path

from kavel.adapters.base import ModelAdapter

PROPOSER_PROMPT = """You are the proposer in Kavel's self-improvement loop. Kavel is an agent
harness whose objective is TOKENS-PER-SOLVE: every accepted edit must improve TPS without
regressing pass rate.

You may edit ONLY the harness genome (kavel.toml) shown below. You may flip values, rewrite
instruction strings, or author a new SKILL.md and register it under [skills].paths. Nothing else.
Constraints: ONE mechanism per candidate, minimal diff, no architecture rewrites.
Do not re-propose anything in the previously-rejected list.

EVIDENCE BUNDLE (top failure + waste clusters mined from {n_runs} runs, pass rate {pass_rate:.0%}):

Waste clusters (ranked by support x magnitude):
{waste}

Failure clusters:
{failure}

Previously rejected edits (do not re-propose):
{rejected}

CURRENT GENOME (kavel.toml):
```toml
{genome}
```

Produce exactly {k} materially distinct candidates. For EACH candidate output a fenced block:

```candidate
{{"targeted_cluster": "...", "edited_surface": "...", "expected_effect": "...", "regression_risk": "..."}}
```toml
<the complete new kavel.toml content>
```
"""


def render_prompt(bundle: dict, k: int = 3) -> str:
    fmt = lambda cs: "\n".join(f"- {json.dumps(c)}" for c in cs) or "(none)"
    return PROPOSER_PROMPT.format(
        n_runs=bundle["n_runs"],
        pass_rate=bundle["pass_rate"],
        waste=fmt(bundle["waste_clusters"]),
        failure=fmt(bundle["failure_clusters"]),
        rejected=fmt(bundle["previously_rejected"]),
        genome=bundle["genome"],
        k=k,
    )


CANDIDATE_RE = re.compile(
    r"```candidate\s*\n(\{.*?\})\s*\n```toml\s*\n(.*?)```", re.DOTALL
)


def parse_candidates(text: str) -> list[dict]:
    """Parse proposer output into [{audit, toml}] - invalid TOML is dropped."""
    out = []
    for audit_json, toml_text in CANDIDATE_RE.findall(text):
        try:
            audit = json.loads(audit_json)
            tomllib.loads(toml_text)  # syntax gate only
        except (json.JSONDecodeError, tomllib.TOMLDecodeError):
            continue
        out.append({"audit": audit, "toml": toml_text.strip() + "\n"})
    return out


def propose_self(bundle: dict, model: ModelAdapter, k: int = 3) -> list[dict]:
    """--self mode: the subject model is its own proposer."""
    msg, _, _ = model.complete(
        [{"role": "user", "content": render_prompt(bundle, k)}], tools=[]
    )
    return parse_candidates(msg.get("content") or "")


def write_candidates(candidates: list[dict], outdir: str | Path = "traces/candidates") -> list[Path]:
    outdir = Path(outdir)
    outdir.mkdir(parents=True, exist_ok=True)
    paths = []
    for i, c in enumerate(candidates, 1):
        p = outdir / f"candidate_{i}.toml"
        p.write_text(c["toml"], encoding="utf-8")
        (outdir / f"candidate_{i}.audit.json").write_text(json.dumps(c["audit"], indent=2))
        paths.append(p)
    return paths
