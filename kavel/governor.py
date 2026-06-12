"""The token governor (§4.4) - a chess clock, not a turn cap.

Meters the actual resource (tokens), not turns. Simultaneously a
performance mechanism (artifact-early pressure, token-denominated) and the
project's self-defense mechanism: no candidate harness in the improvement
loop can blow the eval budget, because the harness itself enforces the cap.

Whether the model SEES the gauge (show_gauge), the tier thresholds, and
the note texts are all genome surfaces - budget awareness sharpens some
models and panics others; the loop discovers which per model.
"""

from __future__ import annotations

import os

from kavel.harness import Budget

TIER_NOTES = {
    "halftime": "Budget half spent. Prioritize the required artifact over further exploration.",
    "wrapup": (
        "Wrap-up mode: produce the required output now with minimal verification. "
        "Do not start new explorations."
    ),
}


class Governor:
    def __init__(self, cfg: Budget, enabled: bool = True):
        self.cfg = cfg
        self.enabled = enabled
        self.spent = 0
        self._announced: set[str] = set()
        # Model-capacity override: verbose reasoners (v4-pro ~4.4x output) need a
        # larger task budget or the cap converts verbosity into pure cap-hits.
        self.cap = int(os.environ.get("KAVEL_MAX_TASK_TOKENS") or cfg.max_tokens_per_task)

    def add(self, tokens: int) -> None:
        self.spent += tokens

    @property
    def fraction(self) -> float:
        return self.spent / self.cap

    @property
    def tier(self) -> str:
        if self.fraction >= 1.0:
            return "exhausted"
        if self.fraction >= self.cfg.wrapup_threshold:
            return "wrapup"
        if self.fraction >= self.cfg.halftime_threshold:
            return "halftime"
        return "silent"

    @property
    def exhausted(self) -> bool:
        return self.enabled and self.fraction >= 1.0

    def note(self) -> tuple[str, str] | None:
        """Returns (tier, note_text) once per tier crossing, or None.

        Notes are appended as user-role messages, never injected into the
        system block - cache-stable prompting (§3.2). Suppressed entirely
        when show_gauge is off; the hard stop still applies.
        """
        if not self.enabled:
            return None
        tier = self.tier
        if tier in ("halftime", "wrapup") and tier not in self._announced:
            self._announced.add(tier)
            if self.cfg.show_gauge:
                return tier, TIER_NOTES[tier]
            return tier, ""  # tier crossing is still traced, silently
        return None
