import json

import pytest

from kavel.adapters.base import post_json_with_retries


class StubResponse:
    def __init__(self, status_code=200, body=None, text=""):
        self.status_code = status_code
        self._body = body
        self.text = text

    def raise_for_status(self):
        pass

    def json(self):
        if self._body is None:
            raise json.JSONDecodeError("Expecting value", "doc", 0)
        return self._body


class StubClient:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = 0

    def post(self, url, json=None, headers=None):
        self.calls += 1
        return self.responses.pop(0)


def test_retries_recover_from_malformed_body(monkeypatch):
    monkeypatch.setattr("kavel.adapters.base.time", __import__("time"))
    monkeypatch.setattr("time.sleep", lambda s: None)
    client = StubClient([
        StubResponse(body=None),                       # non-JSON body (the real crash)
        StubResponse(status_code=502, text="bad gw"),  # 5xx
        StubResponse(body={"error": {"code": 429}}),   # provider error payload
        StubResponse(body={"ok": True}),
    ])
    data = post_json_with_retries(client, "http://x", json_body={}, headers={}, attempts=4)
    assert data == {"ok": True}
    assert client.calls == 4


def test_retries_exhaust_and_raise(monkeypatch):
    monkeypatch.setattr("time.sleep", lambda s: None)
    client = StubClient([StubResponse(status_code=500, text="down")] * 3)
    with pytest.raises(RuntimeError, match="after 3 attempts"):
        post_json_with_retries(client, "http://x", json_body={}, headers={}, attempts=3)
