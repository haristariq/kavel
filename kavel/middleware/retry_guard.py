"""Retry guard (§4.6): blocks exact-command retries after failure.

If a bash command failed (nonzero exit) and the agent issues the byte-
identical command again, the call is intercepted before execution and a
~20-token rejection is returned instead - demanding a parameter or
strategy change. Re-running a command that previously SUCCEEDED is
allowed (legitimate re-verification); dedupe handles its output cost.
"""

from __future__ import annotations

import hashlib


def cmd_hash(command: str) -> str:
    return hashlib.sha256(command.strip().encode("utf-8")).hexdigest()[:12]


class RetryGuard:
    def __init__(self, enabled: bool = True):
        self.enabled = enabled
        self._failed: dict[str, int] = {}  # cmd_hash -> exit code

    def check(self, command: str) -> str | None:
        """Returns a rejection message if this exact command already failed."""
        if not self.enabled:
            return None
        h = cmd_hash(command)
        if h in self._failed:
            return (
                f"[blocked] This exact command already failed (exit {self._failed[h]}). "
                "Retrying verbatim wastes tokens - change parameters, fix the cause, "
                "or try a different strategy."
            )
        return None

    def record(self, command: str, exit_code: int) -> None:
        h = cmd_hash(command)
        if exit_code != 0:
            self._failed[h] = exit_code
        else:
            self._failed.pop(h, None)  # fixed environments unblock the command
