"""OpenRouter adapter - the eval workhorse. Spend caps live here.

A hard client-side spend cap backs up the account-level cap on the
OpenRouter dashboard: every response's usage is priced and accumulated in
a small on-disk ledger; once the cap is hit, the adapter refuses further
calls rather than burning budget.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

from kavel.adapters.openai_compat import OpenAICompatAdapter
from kavel.trace import Usage, pricing_for


class SpendCapExceeded(RuntimeError):
    pass


class OpenRouterAdapter(OpenAICompatAdapter):
    def __init__(
        self,
        model: str,
        api_key: str | None = None,
        spend_cap_usd: float = 40.0,
        ledger_path: str | Path = "traces/openrouter_spend.json",
        max_tokens: int = 8192,
    ):
        super().__init__(
            model=model,
            api_key=api_key or os.environ.get("OPENROUTER_API_KEY", ""),
            base_url="https://openrouter.ai/api/v1",
            max_tokens=max_tokens,
            extra_headers={
                "HTTP-Referer": "https://github.com/kavel-dev/kavel",
                "X-Title": "Kavel",
            },
            # Always route to the cheapest available provider. OpenRouter's
            # headline price is often an unroutable first-party endpoint; default
            # routing can be 3.4x the floor (measured on v4-pro: DigitalOcean
            # $1.48/M vs price-sorted $0.76/M).
            extra_body={"provider": {"sort": "price"}},
        )
        self.spend_cap_usd = float(os.environ.get("KAVEL_SPEND_CAP") or spend_cap_usd)
        self.ledger_path = Path(ledger_path)
        self.pricing = pricing_for(model)
        self._vision: bool | None = None

    @property
    def supports_vision(self) -> bool:
        """Auto-detect image-input support from OpenRouter's model metadata,
        cached per adapter. So the harness adapts to whatever model it's given -
        no per-model config. Unknown/offline → False (never send images blind)."""
        if self._vision is None:
            try:
                r = self._client.get(
                    f"{self.base_url}/models",
                    headers={"Authorization": f"Bearer {self.api_key}"},
                )
                mods: list = []
                for m in r.json().get("data", []):
                    if m.get("id") == self.model:
                        mods = (m.get("architecture") or {}).get("input_modalities") or []
                        break
                self._vision = "image" in mods
            except Exception:
                self._vision = False
        return self._vision

    def _spent(self) -> float:
        if self.ledger_path.exists():
            return json.loads(self.ledger_path.read_text()).get("usd", 0.0)
        return 0.0

    def _record_spend(self, usd: float) -> None:
        self.ledger_path.parent.mkdir(parents=True, exist_ok=True)
        self.ledger_path.write_text(json.dumps({"usd": self._spent() + usd}))

    def complete(self, messages: list[dict], tools: list[dict]) -> tuple[dict, Usage, int]:
        spent = self._spent()
        if spent >= self.spend_cap_usd:
            raise SpendCapExceeded(
                f"OpenRouter spend ledger at ${spent:.2f} >= cap ${self.spend_cap_usd:.2f}. "
                "Raise the cap explicitly to continue."
            )
        message, usage, latency_ms = super().complete(messages, tools)
        self._record_spend(self.pricing.cost(usage))
        return message, usage, latency_ms
