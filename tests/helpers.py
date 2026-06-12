"""Test helpers: a scripted adapter that plays canned assistant turns."""

from __future__ import annotations

from kavel.trace import Usage


def call(name: str, _id: str = None, **arguments) -> dict:
    return {"id": _id or f"call_{name}_{id(arguments) % 9999}", "name": name, "arguments": arguments}


def turn(content: str = "", *tool_calls: dict) -> dict:
    msg = {"role": "assistant", "content": content}
    if tool_calls:
        msg["tool_calls"] = list(tool_calls)
    return msg


def done_call(summary: str, command: str, expected: str) -> dict:
    return call(
        "done",
        summary=summary,
        verification_evidence={"command": command, "expected_output": expected},
    )


class ScriptedAdapter:
    """Returns a fixed sequence of assistant messages, one per complete()."""

    def __init__(self, turns: list[dict], model: str = "scripted", usage: Usage | None = None):
        self.model = model
        self.turns = list(turns)
        self.usage = usage or Usage(input_fresh=100, input_cache_read=400, output=50)
        self.calls_made = 0

    def complete(self, messages, tools):
        if not self.turns:
            raise AssertionError("ScriptedAdapter exhausted - agent made more calls than scripted")
        self.calls_made += 1
        return self.turns.pop(0), self.usage, 5
