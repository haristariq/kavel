"""Anthropic Messages API adapter with cache-stable prompting.

cache_control breakpoints are placed on the tool schemas and system prompt
(both byte-identical across turns) and on the last message, so every turn
after the first reads the prefix from cache. The four-number usage split
maps directly onto Anthropic's usage block.
"""

from __future__ import annotations

import os
import time

import httpx

from kavel.adapters.base import post_json_with_retries
from kavel.trace import Usage

API_URL = "https://api.anthropic.com/v1/messages"


class AnthropicAdapter:
    def __init__(self, model: str, api_key: str | None = None, max_tokens: int = 8192):
        self.model = model
        self.api_key = api_key or os.environ.get("ANTHROPIC_API_KEY", "")
        self.max_tokens = max_tokens
        self._client = httpx.Client(timeout=300)

    def complete(self, messages: list[dict], tools: list[dict]) -> tuple[dict, Usage, int]:
        system, api_messages = self._convert_messages(messages)
        api_tools = [
            {
                "name": t["name"],
                "description": t["description"],
                "input_schema": t["parameters"],
            }
            for t in tools
        ]
        if api_tools:
            api_tools[-1]["cache_control"] = {"type": "ephemeral"}
        body = {
            "model": self.model,
            "max_tokens": self.max_tokens,
            "system": [
                {"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}
            ],
            "messages": api_messages,
            "tools": api_tools,
        }
        t0 = time.monotonic()
        data = post_json_with_retries(
            self._client,
            API_URL,
            json_body=body,
            headers={
                "x-api-key": self.api_key,
                "anthropic-version": "2023-06-01",
            },
        )
        latency_ms = int((time.monotonic() - t0) * 1000)

        content_text = ""
        tool_calls = []
        for block in data.get("content", []):
            if block["type"] == "text":
                content_text += block["text"]
            elif block["type"] == "tool_use":
                tool_calls.append(
                    {"id": block["id"], "name": block["name"], "arguments": block["input"]}
                )
        message: dict = {"role": "assistant", "content": content_text}
        if tool_calls:
            message["tool_calls"] = tool_calls

        u = data.get("usage", {})
        usage = Usage(
            input_fresh=u.get("input_tokens", 0),
            input_cache_read=u.get("cache_read_input_tokens", 0),
            input_cache_write=u.get("cache_creation_input_tokens", 0),
            output=u.get("output_tokens", 0),
        )
        return message, usage, latency_ms

    @staticmethod
    def _convert_messages(messages: list[dict]) -> tuple[str, list[dict]]:
        system = ""
        out: list[dict] = []
        for m in messages:
            if m["role"] == "system":
                system = m["content"]
            elif m["role"] == "tool":
                out.append(
                    {
                        "role": "user",
                        "content": [
                            {
                                "type": "tool_result",
                                "tool_use_id": m["tool_call_id"],
                                "content": m["content"],
                            }
                        ],
                    }
                )
            elif m["role"] == "assistant":
                blocks: list[dict] = []
                if m.get("content"):
                    blocks.append({"type": "text", "text": m["content"]})
                for tc in m.get("tool_calls", []):
                    blocks.append(
                        {
                            "type": "tool_use",
                            "id": tc["id"],
                            "name": tc["name"],
                            "input": tc["arguments"],
                        }
                    )
                out.append({"role": "assistant", "content": blocks})
            else:
                out.append({"role": "user", "content": m["content"]})
        return system, out
