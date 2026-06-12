"""OpenAI-compatible chat-completions adapter.

Covers OpenAI itself, vLLM, and most local servers. Cached-token counts
come from `usage.prompt_tokens_details.cached_tokens` when the server
reports them (OpenAI does; many local servers return zero).
"""

from __future__ import annotations

import json
import os
import time

import httpx

from kavel.adapters.base import post_json_with_retries
from kavel.trace import Usage


class OpenAICompatAdapter:
    # Whether the active model accepts image input. The harness reads this to
    # decide if read_file may return images. Conservative default: text-only.
    # Providers that can introspect modality (OpenRouter) override it.
    supports_vision = False

    def __init__(
        self,
        model: str,
        api_key: str | None = None,
        base_url: str = "https://api.openai.com/v1",
        max_tokens: int = 8192,
        extra_headers: dict | None = None,
        extra_body: dict | None = None,
    ):
        self.model = model
        self.api_key = api_key or os.environ.get("OPENAI_API_KEY", "")
        self.base_url = base_url.rstrip("/")
        # Env overrides let an eval set reasoning depth / output budget without
        # touching call sites; unset → unchanged behavior for DeepSeek runs.
        self.max_tokens = int(os.environ.get("KAVEL_MAX_TOKENS") or max_tokens)
        self.reasoning_effort = os.environ.get("KAVEL_REASONING_EFFORT") or None
        self.extra_headers = extra_headers or {}
        self.extra_body = extra_body or {}  # provider routing etc. (OpenRouter)
        self._client = httpx.Client(timeout=300)

    def complete(self, messages: list[dict], tools: list[dict]) -> tuple[dict, Usage, int]:
        api_messages = []
        for m in messages:
            if m["role"] == "assistant" and m.get("tool_calls"):
                api_messages.append(
                    {
                        "role": "assistant",
                        "content": m.get("content") or None,
                        "tool_calls": [
                            {
                                "id": tc["id"],
                                "type": "function",
                                "function": {
                                    "name": tc["name"],
                                    "arguments": json.dumps(tc["arguments"]),
                                },
                            }
                            for tc in m["tool_calls"]
                        ],
                    }
                )
            elif m["role"] == "tool":
                api_messages.append(
                    {
                        "role": "tool",
                        "tool_call_id": m["tool_call_id"],
                        "content": m["content"],
                    }
                )
            else:
                api_messages.append({"role": m["role"], "content": m["content"]})

        body: dict = {
            "model": self.model,
            "messages": api_messages,
            "max_tokens": self.max_tokens,
        }
        if self.reasoning_effort:
            body["reasoning"] = {"effort": self.reasoning_effort}
        body.update(self.extra_body)
        if tools:
            body["tools"] = [
                {
                    "type": "function",
                    "function": {
                        "name": t["name"],
                        "description": t["description"],
                        "parameters": t["parameters"],
                    },
                }
                for t in tools
            ]

        t0 = time.monotonic()
        data = post_json_with_retries(
            self._client,
            f"{self.base_url}/chat/completions",
            json_body=body,
            headers={"Authorization": f"Bearer {self.api_key}", **self.extra_headers},
        )
        latency_ms = int((time.monotonic() - t0) * 1000)

        choice = data["choices"][0]["message"]
        message: dict = {"role": "assistant", "content": choice.get("content") or ""}
        if choice.get("tool_calls"):
            message["tool_calls"] = []
            for tc in choice["tool_calls"]:
                try:
                    args = json.loads(tc["function"]["arguments"] or "{}")
                except json.JSONDecodeError:
                    args = {"_raw": tc["function"]["arguments"]}
                message["tool_calls"].append(
                    {"id": tc["id"], "name": tc["function"]["name"], "arguments": args}
                )

        u = data.get("usage") or {}
        # OpenAI reports cached input under prompt_tokens_details; DeepSeek
        # reports it as prompt_cache_hit_tokens.
        cached = (u.get("prompt_tokens_details") or {}).get("cached_tokens", 0) or u.get(
            "prompt_cache_hit_tokens", 0
        )
        usage = Usage(
            input_fresh=max(0, u.get("prompt_tokens", 0) - cached),
            input_cache_read=cached,
            input_cache_write=0,
            output=u.get("completion_tokens", 0),
            # Reasoning tokens are a subset of completion_tokens (already in
            # `output`); recorded separately for visibility on reasoning models.
            reasoning=(u.get("completion_tokens_details") or {}).get("reasoning_tokens", 0) or 0,
        )
        return message, usage, latency_ms
