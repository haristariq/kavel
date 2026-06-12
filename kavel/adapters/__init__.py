"""Adapter factory: pick a provider from a model spec string.

Spec formats:
    anthropic:claude-haiku-4-5-20251001
    openai:gpt-4o-mini
    deepseek:deepseek-v4-flash
    openrouter:qwen/qwen3-coder
    replay:traces/golden/toy.calls.jsonl
A bare model name defaults to openrouter (the eval workhorse).
"""

from __future__ import annotations

import os

from kavel.adapters.base import ModelAdapter, context_tokens, estimate_tokens, request_hash
from kavel.adapters.anthropic import AnthropicAdapter
from kavel.adapters.openai_compat import OpenAICompatAdapter
from kavel.adapters.openrouter import OpenRouterAdapter
from kavel.adapters.replay import RecordingAdapter, ReplayAdapter

__all__ = [
    "ModelAdapter",
    "AnthropicAdapter",
    "OpenAICompatAdapter",
    "OpenRouterAdapter",
    "RecordingAdapter",
    "ReplayAdapter",
    "make_adapter",
    "request_hash",
    "estimate_tokens",
    "context_tokens",
]


def make_adapter(spec: str, record_path: str | None = None) -> ModelAdapter:
    provider, _, model = spec.partition(":")
    if not model:
        provider, model = "openrouter", provider
    if provider == "anthropic":
        adapter: ModelAdapter = AnthropicAdapter(model)
    elif provider == "openai":
        adapter = OpenAICompatAdapter(model)
    elif provider == "deepseek":
        adapter = OpenAICompatAdapter(
            model,
            api_key=os.environ.get("DEEPSEEK_API_KEY", ""),
            base_url="https://api.deepseek.com/v1",
        )
    elif provider == "openrouter":
        adapter = OpenRouterAdapter(model)
    elif provider == "replay":
        return ReplayAdapter(model)
    else:
        raise ValueError(f"unknown provider {provider!r} in model spec {spec!r}")
    if record_path or os.environ.get("KAVEL_RECORD") == "1":
        adapter = RecordingAdapter(adapter, record_path or "traces/recording.calls.jsonl")
    return adapter
