"""Compaction with handoff (§4.3): context reset, not context squeeze.

When live context exceeds the trigger, a single cheap-model call distills
the trajectory into STATE.md under the five fixed headings, then the loop
restarts with a fresh context = system + task + new STATE.md. The shell
session and filesystem persist - the model's memory is what resets.
"""

from __future__ import annotations

import json
import re

from kavel.adapters.base import ModelAdapter
from kavel.context import ledger
from kavel.harness import Compaction
from kavel.trace import Usage

DISTILL_PROMPT = """You are compacting an agent trajectory into a handoff state file.
Read the trajectory below and produce ONLY a JSON object with these keys
(each value a concise markdown string, bullet lists preferred):
{sections}

Be specific: exact file paths, exact commands, exact error messages.
The next agent context starts from ONLY this file - anything you omit is lost.

TRAJECTORY:
{trajectory}"""


def render_trajectory(messages: list[dict], max_chars: int = 40_000) -> str:
    parts: list[str] = []
    for m in messages:
        if m["role"] == "system":
            continue
        if m["role"] == "assistant":
            if m.get("content"):
                parts.append(f"[assistant] {m['content']}")
            for tc in m.get("tool_calls", []):
                parts.append(f"[call {tc['name']}] {json.dumps(tc['arguments'])[:500]}")
        elif m["role"] == "tool":
            parts.append(f"[result] {str(m['content'])[:1500]}")
        else:
            parts.append(f"[user] {str(m['content'])[:1500]}")
    text = "\n".join(parts)
    return text[-max_chars:]


def compact(
    messages: list[dict],
    workdir: str,
    cfg: Compaction,
    cheap_model: ModelAdapter,
    handoff_n: int,
) -> tuple[str, Usage]:
    """Distill -> write STATE.md -> return (state_text, distill_usage)."""
    prompt = DISTILL_PROMPT.format(
        sections=", ".join(f'"{s}"' for s in cfg.handoff_sections),
        trajectory=render_trajectory(messages),
    )
    msg, usage, _ = cheap_model.complete(
        [{"role": "user", "content": prompt}], tools=[]
    )
    sections = _parse_sections(msg.get("content", ""), cfg.handoff_sections)
    state_text = ledger.write_state(workdir, sections, handoff_n)
    return state_text, usage


def _parse_sections(text: str, keys: list[str]) -> dict[str, str]:
    match = re.search(r"\{.*\}", text, re.DOTALL)
    if match:
        try:
            data = json.loads(match.group())
            return {k: str(data.get(k, "")) for k in keys}
        except json.JSONDecodeError:
            pass
    # Distiller didn't return JSON: keep the raw text under "facts" rather
    # than losing the handoff entirely.
    return {keys[0] if keys else "facts": text.strip()}
