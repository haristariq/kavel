"""ModelAdapter protocol and the neutral internal message format.

Internal format (provider-agnostic; adapters translate at the edge):

    message  = {"role": "system"|"user"|"assistant"|"tool", "content": str}
    assistant messages may carry:
        "tool_calls": [{"id": str, "name": str, "arguments": dict}]
    tool results carry:
        "tool_call_id": str

    tool spec = {"name": str, "description": str, "parameters": <JSON schema>}

complete() returns (assistant_message, Usage, latency_ms).
"""

from __future__ import annotations

import json
import hashlib
import time
from typing import Protocol

import httpx

from kavel.trace import Usage


class TransientAPIError(RuntimeError):
    pass


def post_json_with_retries(
    client: httpx.Client, url: str, *, json_body: dict, headers: dict, attempts: int = 4
) -> dict:
    """POST and parse JSON, retrying transient failures: 429/5xx statuses,
    transport errors, non-JSON bodies, and provider error payloads. A real
    validation run died on OpenRouter returning a malformed body mid-bench.
    """
    last_exc: Exception | None = None
    for attempt in range(attempts):
        try:
            resp = client.post(url, json=json_body, headers=headers)
            if resp.status_code == 429 or resp.status_code >= 500:
                raise TransientAPIError(f"HTTP {resp.status_code}: {resp.text[:200]}")
            resp.raise_for_status()
            data = resp.json()
            if isinstance(data, dict) and data.get("error"):
                raise TransientAPIError(str(data["error"])[:300])
            return data
        except (TransientAPIError, httpx.TransportError, json.JSONDecodeError) as e:
            last_exc = e
            if attempt < attempts - 1:
                time.sleep(min(2 ** attempt * 2, 20))
    raise RuntimeError(f"API call failed after {attempts} attempts: {last_exc}")


class ModelAdapter(Protocol):
    model: str

    def complete(
        self, messages: list[dict], tools: list[dict]
    ) -> tuple[dict, Usage, int]: ...


def request_hash(model: str, messages: list[dict], tools: list[dict]) -> str:
    """Stable key for record/replay: hash of the full request."""
    blob = json.dumps(
        {"model": model, "messages": messages, "tools": tools},
        sort_keys=True,
        ensure_ascii=False,
    )
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()[:16]


def estimate_tokens(text: str) -> int:
    """Cheap context-size estimate (chars/4) for the compaction trigger.

    Only used for local decisions, never for reported metrics - those come
    from provider-returned usage.
    """
    return len(text) // 4


def context_tokens(messages: list[dict]) -> int:
    total = 0
    for m in messages:
        total += estimate_tokens(str(m.get("content", "")))
        for tc in m.get("tool_calls", []):
            total += estimate_tokens(json.dumps(tc.get("arguments", {})))
    return total
