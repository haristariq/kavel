"""Loop breaker (§4.6): repeated-call and no-progress detection.

Deterministic, no LLM. A sliding window over tool calls flags (a) ≥3
identical command strings in the window, or (b) N consecutive turns with
zero filesystem state change (cheap mtime/size snapshot). On trigger, a
redirect note is appended as a user-role message.
"""

from __future__ import annotations

import os
from collections import deque
from pathlib import Path

from kavel.harness import Middleware

REDIRECT = (
    "You appear stuck. Summarize the evidence you have so far, pick the smallest "
    "next implementation step, and run one targeted verification."
)

SKIP_DIRS = {".git", "node_modules", ".venv", "venv", "__pycache__"}


def fs_snapshot(workdir: str | Path, max_files: int = 5000) -> frozenset:
    """Cheap state fingerprint: (path, mtime_ns, size) for every file."""
    entries = []
    for root, dirs, files in os.walk(workdir):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
        for f in files:
            p = Path(root) / f
            try:
                st = p.stat()
                entries.append((str(p), st.st_mtime_ns, st.st_size))
            except OSError:
                continue
            if len(entries) >= max_files:
                return frozenset(entries)
    return frozenset(entries)


class LoopBreaker:
    def __init__(self, cfg: Middleware, workdir: str = ".", enabled: bool = True, snapshot_fn=None):
        self.cfg = cfg
        self.enabled = enabled
        self._snapshot_fn = snapshot_fn or (lambda: fs_snapshot(workdir))
        self._window: deque[str] = deque(maxlen=cfg.loop_breaker_window)
        self._last_snapshot = self._snapshot_fn() if enabled else frozenset()
        self._no_progress_streak = 0

    def observe_call(self, cmd_key: str) -> str | None:
        """Call after each tool call. Returns a redirect note or None."""
        if not self.enabled:
            return None
        self._window.append(cmd_key)
        if len(self._window) >= 3 and list(self._window).count(cmd_key) >= 3:
            self._window.clear()
            return REDIRECT + " (You have repeated the same call 3+ times.)"
        return None

    def observe_turn(self) -> str | None:
        """Call at end of each turn. Returns a redirect note or None.

        Re-fires at every multiple of no_progress_turns within a streak with
        escalating pressure - a single polite nudge once per streak let a
        real run dither for 17 more turns after the redirect.
        """
        if not self.enabled:
            return None
        snap = self._snapshot_fn()
        if snap == self._last_snapshot:
            self._no_progress_streak += 1
        else:
            self._no_progress_streak = 0
        self._last_snapshot = snap
        streak, period = self._no_progress_streak, self.cfg.no_progress_turns
        if streak >= period and streak % period == 0:
            if streak == period:
                return REDIRECT + f" ({streak} turns with no filesystem change.)"
            return (
                f"You have made no filesystem change for {streak} turns. If the task is "
                "complete, call done NOW with verification_evidence - further "
                "exploration is wasted budget. If it is not complete, make a concrete "
                "edit this turn."
            )
        return None
