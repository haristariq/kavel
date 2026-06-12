"""Record/replay layer (§3.4) - develop the harness at zero token cost.

RecordingAdapter wraps a live adapter and captures every request/response
pair keyed by a hash of the full request (KAVEL_RECORD=1 turns it on in
the CLI). ReplayAdapter serves responses from a recording instead of
calling any API - deterministic, offline, free.

Replay lookup is hash-first, then falls back to sequential order, so
golden traces survive harmless harness refactors (e.g. a reworded
governor note changes the request hash but not the response sequence).
A strict mode disables the fallback for true regression pinning.
"""

from __future__ import annotations

import json
from pathlib import Path

from kavel.adapters.base import ModelAdapter, request_hash
from kavel.trace import Usage


class RecordingAdapter:
    def __init__(self, inner: ModelAdapter, record_path: str | Path):
        self.inner = inner
        self.model = inner.model
        self.record_path = Path(record_path)
        self.record_path.parent.mkdir(parents=True, exist_ok=True)

    def complete(self, messages: list[dict], tools: list[dict]) -> tuple[dict, Usage, int]:
        message, usage, latency_ms = self.inner.complete(messages, tools)
        entry = {
            "hash": request_hash(self.model, messages, tools),
            "model": self.model,
            "response": message,
            "usage": vars(usage),
            "latency_ms": latency_ms,
        }
        with self.record_path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(entry, ensure_ascii=False) + "\n")
        return message, usage, latency_ms


class ReplayExhausted(RuntimeError):
    pass


class ReplayAdapter:
    def __init__(self, record_path: str | Path, strict: bool = False):
        self.record_path = Path(record_path)
        self.strict = strict
        self.entries: list[dict] = []
        with self.record_path.open(encoding="utf-8") as fh:
            for line in fh:
                if line.strip():
                    self.entries.append(json.loads(line))
        if not self.entries:
            raise ReplayExhausted(f"no recorded calls in {record_path}")
        self.model = self.entries[0]["model"]
        self._cursor = 0
        self._used: set[int] = set()

    def complete(self, messages: list[dict], tools: list[dict]) -> tuple[dict, Usage, int]:
        h = request_hash(self.model, messages, tools)
        idx = next(
            (i for i, e in enumerate(self.entries) if e["hash"] == h and i not in self._used),
            None,
        )
        if idx is None:
            if self.strict:
                raise ReplayExhausted(f"no recorded response for request hash {h}")
            idx = next((i for i in range(self._cursor, len(self.entries)) if i not in self._used), None)
            if idx is None:
                raise ReplayExhausted("recording exhausted: harness made more calls than were recorded")
        self._used.add(idx)
        self._cursor = idx + 1
        e = self.entries[idx]
        return e["response"], Usage(**e["usage"]), e["latency_ms"]
