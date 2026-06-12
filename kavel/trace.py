"""JSONL trace recorder + cost accounting.

Built FIRST, per the plan: every other component reports into this.
One JSONL file per task run; every event is one line. The trace is the
substrate for the miner, the report, and all cost accounting.

Event vocabulary (see Kavel_implementation.md §5):
    meta, recon, llm, tool, governor, compaction, middleware,
    evidence, checker, final
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass
from pathlib import Path


@dataclass
class Usage:
    """Four-number accounting per LLM call. Cache-aware by design."""

    input_fresh: int = 0
    input_cache_read: int = 0
    input_cache_write: int = 0
    output: int = 0
    reasoning: int = 0  # subset of output (reasoning models). Informational -
    # NOT added to total/cost again; it's already inside `output`.

    @property
    def input_total(self) -> int:
        return self.input_fresh + self.input_cache_read + self.input_cache_write

    @property
    def total(self) -> int:
        return self.input_total + self.output

    def __add__(self, other: "Usage") -> "Usage":
        return Usage(
            self.input_fresh + other.input_fresh,
            self.input_cache_read + other.input_cache_read,
            self.input_cache_write + other.input_cache_write,
            self.output + other.output,
            self.reasoning + other.reasoning,
        )


@dataclass
class Pricing:
    """USD per million tokens. Cache multipliers follow provider pricing
    (Anthropic: reads ~0.1x input price, writes ~1.25x)."""

    input_per_mtok: float
    output_per_mtok: float
    cache_read_mult: float = 0.1
    cache_write_mult: float = 1.25

    def cost(self, u: Usage) -> float:
        inp = self.input_per_mtok / 1e6
        return (
            u.input_fresh * inp
            + u.input_cache_read * inp * self.cache_read_mult
            + u.input_cache_write * inp * self.cache_write_mult
            + u.output * self.output_per_mtok / 1e6
        )


# Known-model defaults; anything unknown falls back to FALLBACK_PRICING so
# CPS is never silently zero. Override via TraceRecorder(pricing=...).
PRICING_TABLE: dict[str, Pricing] = {
    "claude-fable-5": Pricing(5.0, 25.0),
    "claude-opus-4-8": Pricing(15.0, 75.0),
    "claude-sonnet-4-6": Pricing(3.0, 15.0),
    "claude-haiku-4-5-20251001": Pricing(1.0, 5.0),
    "gpt-4o-mini": Pricing(0.15, 0.6, cache_read_mult=0.5, cache_write_mult=1.0),
    # OpenAI GPT-5.5 on OpenRouter (live rates): $5/M in, $30/M out, cache
    # reads $0.5/M (mult 0.10), no cache-write premium.
    "gpt-5.5": Pricing(5.0, 30.0, cache_read_mult=0.10, cache_write_mult=1.0),
    # DeepSeek V4 on OpenRouter (June 2026 live rates - what we actually
    # pay). Flash cache reads are only ~5x cheaper than fresh (mult 0.20);
    # Pro's are ~120x cheaper (mult 0.008). deepseek-chat/-reasoner are V4
    # Flash aliases until 2026-07-24.
    "deepseek-v4-flash": Pricing(0.098, 0.197, cache_read_mult=0.20, cache_write_mult=1.0),
    # v4-pro: the 0.435/0.87 first-party rate is NOT routable for us ("no
    # endpoints matching data policy"); price-sorted routing lands on Baidu/
    # StreamLake ~0.76-0.87/M in. Priced at StreamLake's 0.87/1.74 (cache
    # 0.0725/M) so the spend ledger over-estimates slightly and the cap trips safe.
    "deepseek-v4-pro": Pricing(0.87, 1.74, cache_read_mult=0.0833, cache_write_mult=1.0),
    "deepseek-chat": Pricing(0.098, 0.197, cache_read_mult=0.20, cache_write_mult=1.0),
    "deepseek-reasoner": Pricing(0.098, 0.197, cache_read_mult=0.20, cache_write_mult=1.0),
}
FALLBACK_PRICING = Pricing(0.5, 1.5)


def pricing_for(model: str) -> Pricing:
    for key, p in PRICING_TABLE.items():
        if key in model:
            return p
    return FALLBACK_PRICING


class TraceRecorder:
    """Append-only JSONL writer with running cost/token totals."""

    def __init__(
        self,
        path: str | Path,
        run_id: str,
        model: str,
        harness_sha: str = "dev",
        seed: int = 0,
        task: str = "",
        pricing: Pricing | None = None,
    ):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.run_id = run_id
        self.model = model
        self.pricing = pricing or pricing_for(model)
        self.usage = Usage()
        self.usd_total = 0.0
        self.tool_calls = 0
        self.handoffs = 0
        self._t0 = time.monotonic()
        self._fh = self.path.open("a", encoding="utf-8")
        self.emit(
            "meta",
            run_id=run_id,
            model=model,
            harness_sha=harness_sha,
            seed=seed,
            task=task,
        )

    # -- core writer ---------------------------------------------------

    def emit(self, ev: str, **fields) -> dict:
        event = {"ev": ev, **fields}
        self._fh.write(json.dumps(event, ensure_ascii=False) + "\n")
        self._fh.flush()
        return event

    # -- typed emitters ------------------------------------------------

    def recon(self, chars: int, stack: str, test_cmd: str | None) -> None:
        self.emit("recon", chars=chars, stack=stack, test_cmd=test_cmd)

    def llm(self, turn: int, usage: Usage, latency_ms: int) -> float:
        usd = self.pricing.cost(usage)
        self.usage = self.usage + usage
        self.usd_total += usd
        self.emit(
            "llm",
            turn=turn,
            in_fresh=usage.input_fresh,
            in_cache_read=usage.input_cache_read,
            in_cache_write=usage.input_cache_write,
            out=usage.output,
            reasoning=usage.reasoning,
            usd=round(usd, 6),
            latency_ms=latency_ms,
        )
        return usd

    def tool(
        self,
        turn: int,
        name: str,
        cmd_hash: str,
        obs_chars_raw: int,
        obs_chars_sent: int,
        dieted: bool,
        dedupe_hit: bool,
        exit_code: int | None = None,
        cmd: str | None = None,
    ) -> None:
        self.tool_calls += 1
        self.emit(
            "tool",
            turn=turn,
            name=name,
            cmd_hash=cmd_hash,
            # The actual command/path (truncated) - makes traces minable
            # without re-running. The hash-only design blinded the TB2 diff.
            cmd=(cmd or "")[:300],
            obs_chars_raw=obs_chars_raw,
            obs_chars_sent=obs_chars_sent,
            dieted=dieted,
            dedupe_hit=dedupe_hit,
            exit_code=exit_code,
        )

    def governor(self, turn: int, tier: str, budget_spent: float) -> None:
        self.emit("governor", turn=turn, tier=tier, budget_spent=round(budget_spent, 4))

    def compaction(self, turn: int, context_tokens_before: int, state_md_chars: int) -> None:
        self.handoffs += 1
        self.emit(
            "compaction",
            turn=turn,
            context_tokens_before=context_tokens_before,
            state_md_chars=state_md_chars,
            handoff_n=self.handoffs,
        )

    def middleware(self, turn: int, kind: str, detail: str) -> None:
        self.emit("middleware", turn=turn, kind=kind, detail=detail)

    def evidence(self, turn: int, claim: str, rerun: str, reproduced: bool) -> None:
        self.emit("evidence", turn=turn, claim=claim, rerun=rerun, reproduced=reproduced)

    def checker(self, verdict: str, reason: str = "", retry: int = 0) -> None:
        self.emit("checker", verdict=verdict, reason=reason, retry=retry)

    def final(self, outcome: str) -> dict:
        event = self.emit(
            "final",
            outcome=outcome,
            tokens_total=self.usage.total,
            tokens_in_fresh=self.usage.input_fresh,
            tokens_in_cache_read=self.usage.input_cache_read,
            tokens_in_cache_write=self.usage.input_cache_write,
            tokens_out=self.usage.output,
            usd_total=round(self.usd_total, 6),
            wall_s=round(time.monotonic() - self._t0, 1),
            tool_calls=self.tool_calls,
            handoffs=self.handoffs,
        )
        self._fh.close()
        return event

    def close(self) -> None:
        if not self._fh.closed:
            self._fh.close()


def read_trace(path: str | Path) -> list[dict]:
    """Load one trace file (one task run) as a list of events."""
    events = []
    with Path(path).open(encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if line:
                events.append(json.loads(line))
    return events


def aggregate(trace_paths: list[Path]) -> dict:
    """Cross-run aggregation: TPS, CPS, pass rate, cache ratio.

    TPS sums tokens over ALL attempted tasks and divides by solves -
    deliberately punishing both waste and failure (§2). Also reports
    median tokens on solved tasks, which is immune to quit-fast gaming.
    """
    attempted = solved = 0
    tokens_all = 0
    usd_all = 0.0
    cache_read = input_total = 0
    tokens_disc_all = 0.0
    solved_tokens: list[int] = []
    all_tokens: list[int] = []
    for p in trace_paths:
        events = read_trace(p)
        fin = next((e for e in reversed(events) if e["ev"] == "final"), None)
        if fin is None:
            continue
        attempted += 1
        tokens_all += fin["tokens_total"]
        all_tokens.append(fin["tokens_total"])
        # Cache-discounted variant (§2): cache reads count at 0.1x - the
        # provider-typical discount - so cache-stable prompting shows up in
        # the token metric, not just the dollar one.
        tokens_disc_all += (
            fin.get("tokens_in_fresh", 0)
            + 0.1 * fin.get("tokens_in_cache_read", 0)
            + fin.get("tokens_in_cache_write", 0)
            + fin.get("tokens_out", 0)
        )
        usd_all += fin["usd_total"]
        cache_read += fin.get("tokens_in_cache_read", 0)
        input_total += (
            fin.get("tokens_in_fresh", 0)
            + fin.get("tokens_in_cache_read", 0)
            + fin.get("tokens_in_cache_write", 0)
        )
        if fin["outcome"] == "pass":
            solved += 1
            solved_tokens.append(fin["tokens_total"])
    solved_tokens.sort()
    n = len(solved_tokens)
    median_solved = (
        0 if n == 0 else (solved_tokens[n // 2] if n % 2 else (solved_tokens[n // 2 - 1] + solved_tokens[n // 2]) // 2)
    )
    all_tokens.sort()
    return {
        "attempted": attempted,
        "solved": solved,
        "pass_rate": solved / attempted if attempted else 0.0,
        "tokens_total": tokens_all,
        "usd_total": round(usd_all, 4),
        "tps": tokens_all / solved if solved else float("inf"),
        "tps_discounted": tokens_disc_all / solved if solved else float("inf"),
        "cps": usd_all / solved if solved else float("inf"),
        "median_tokens_solved": median_solved,
        # Tail stats: the guards (done-loop abort, escalating redirects)
        # target pathological runs, which a mean TPS hides.
        "p95_tokens": all_tokens[int(0.95 * (len(all_tokens) - 1))] if all_tokens else 0,
        "max_tokens": all_tokens[-1] if all_tokens else 0,
        "cache_read_ratio": cache_read / input_total if input_total else 0.0,
    }
