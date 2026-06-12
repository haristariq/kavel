"""Observation diet (§4.1) - the biggest single token lever.

Truncation with affordance: oversized output becomes head+tail with an
actionable elision marker (naive truncation makes models re-run the whole
command; an actionable marker makes them page). Type-aware digesters
handle the highest-volume output families. Dedupe by content hash kills
the REREAD waste category.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass

from kavel.harness import Diet


@dataclass
class DietResult:
    text: str
    raw_chars: int
    sent_chars: int
    dieted: bool
    dedupe_hit: bool
    content_hash: str


def content_hash(text: str) -> str:
    """Hash with volatile substrings normalized (durations, hex addresses,
    timestamps) so repeated runs of the same passing command dedupe even
    when timing noise differs - a real run re-ran pytest ~10 times and only
    4 deduped because of `in 0.01s` style jitter."""
    normalized = re.sub(r"\b\d+\.\d+s\b", "<T>", text)
    normalized = re.sub(r"0x[0-9a-f]{6,}", "<ADDR>", normalized)
    normalized = re.sub(r"\d{2}:\d{2}:\d{2}", "<TIME>", normalized)
    return hashlib.sha256(normalized.encode("utf-8", errors="replace")).hexdigest()[:16]


# -- type-aware digesters (each ~20 lines of regex, per the plan) -------


def _digest_pytest(text: str) -> str | None:
    """Failure list + first full traceback + summary line; passing noise dropped."""
    if not re.search(r"=+ (test session starts|FAILURES|\d+ passed|\d+ failed)", text):
        return None
    lines = text.splitlines()
    keep: list[str] = []
    fail_lines = [l for l in lines if re.match(r"(FAILED|ERROR) ", l)]
    summary = [l for l in lines if re.search(r"=+ .*(passed|failed|error|no tests ran).* =+", l)]
    tb: list[str] = []
    in_failures = False
    for l in lines:
        if re.match(r"=+ FAILURES =+", l):
            in_failures = True
            continue
        if in_failures:
            if re.match(r"=+ ", l) or (tb and re.match(r"_+ ", l) and any("_ " in t for t in tb)):
                break
            tb.append(l)
    keep.extend(fail_lines[:30])
    if tb:
        keep.append("--- first traceback ---")
        keep.extend(tb[:60])
    keep.extend(summary[-1:])
    digest = "\n".join(keep).strip()
    if not digest or len(digest) >= len(text):
        return None
    return f"[pytest digest - {len(lines)} lines reduced]\n{digest}"


def _digest_file_listing(text: str) -> str | None:
    """ls -R / find walls: depth-capped, count the elided."""
    lines = text.splitlines()
    if len(lines) < 100:
        return None
    # Heuristic: a listing is mostly paths/bare names with no spaces mid-line.
    pathish = sum(1 for l in lines[:200] if l and " " not in l.strip())
    if pathish < 150:
        return None
    shallow = [l for l in lines if l.count("/") <= 2]
    elided = len(lines) - len(shallow)
    if elided <= 0:
        return None
    return "\n".join(shallow[:150]) + f"\n[... {elided} deeper paths elided - narrow with: find PATH -maxdepth 2 ...]"


def _digest_install_log(text: str) -> str | None:
    """pip/npm/apt walls: errors and warnings only, count the OK lines."""
    lines = text.splitlines()
    if len(lines) < 60:
        return None
    markers = ("Collecting ", "Downloading ", "Requirement already satisfied", "Installing collected",
               "added ", "npm warn deprecated", "Unpacking ", "Setting up ", "Preparing to unpack")
    noise = sum(1 for l in lines if any(l.strip().startswith(m) for m in markers))
    if noise < len(lines) * 0.5:
        return None
    keep = [l for l in lines if re.search(r"(error|ERROR|warning|WARNING|fail|Successfully installed)", l)
            and not any(l.strip().startswith(m) for m in markers)]
    return (
        "\n".join(keep[-40:]) + f"\n[install log: {len(lines) - len(keep)} routine lines elided]"
    )


DIGESTERS = [_digest_pytest, _digest_file_listing, _digest_install_log]


# -- generic head/tail truncation with affordance ------------------------


def _truncate(text: str, cfg: Diet, source_hint: str = "") -> str:
    cap = cfg.max_obs_chars
    lines = text.splitlines()
    head = lines[: cfg.head_lines]
    tail = lines[-cfg.tail_lines :] if cfg.tail_lines > 0 else []
    elided = len(lines) - len(head) - len(tail)
    if elided <= 0:
        return text[:cap]
    page_hint = f"sed -n 'START,ENDp' {source_hint}" if source_hint else "re-run piped through: sed -n 'START,ENDp' / grep / head"
    marker = f"[... {elided:,} lines elided - view specific ranges with: {page_hint} ...]"
    h, t = "\n".join(head), "\n".join(tail)
    # Hard-enforce the char ceiling: head/tail are WHOLE lines, so a single
    # enormous line would otherwise blow the budget (an 800KB observation slipped
    # through before). Clip head/tail to leave room for the marker, and as a
    # belt-and-suspenders, hard-cap the final string to `cap`.
    avail = max(0, cap - len(marker) - 2)
    hb = avail * 2 // 3
    tb = avail - hb
    h = h[:hb]
    t = t[-tb:] if tb > 0 else ""          # tb==0 must be empty, NOT the whole tail
    return f"{h}\n{marker}\n{t}"[:cap]


class ObservationDiet:
    """Stateful per-task: holds the dedupe table (hash -> first turn seen)."""

    def __init__(self, cfg: Diet, enabled: bool = True, dedupe_enabled: bool | None = None):
        self.cfg = cfg
        self.enabled = enabled
        self.dedupe_enabled = cfg.dedupe if dedupe_enabled is None else dedupe_enabled
        self._seen: dict[str, int] = {}

    def process(self, raw: str, turn: int, source_hint: str = "") -> DietResult:
        raw_chars = len(raw)
        h = content_hash(raw)

        if self.dedupe_enabled and raw_chars > 200 and h in self._seen:
            text = f"[output identical to turn {self._seen[h]} - content unchanged, not repeated]"
            return DietResult(text, raw_chars, len(text), False, True, h)
        self._seen.setdefault(h, turn)

        if not self.enabled or raw_chars <= self.cfg.max_obs_chars:
            return DietResult(raw, raw_chars, raw_chars, False, False, h)

        for digester in DIGESTERS:
            digested = digester(raw)
            if digested and len(digested) < self.cfg.max_obs_chars:
                return DietResult(digested, raw_chars, len(digested), True, False, h)

        text = _truncate(raw, self.cfg, source_hint)
        return DietResult(text, raw_chars, len(text), True, False, h)
