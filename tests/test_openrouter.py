"""Проверки на локальных данных. HTTP-транспорт никогда не выходит в сеть."""

import json

import httpx
import pytest
import test_core
from test_core import account, process, send

from lecturemind import openrouter, retrieval

student = test_core.student
TOKEN = "temporary-test-token"
HEADERS = {"X-OpenRouter-Key": TOKEN}
SETTINGS = {"external_consent": True, "model": "openrouter/free"}
QUESTION = {"question": "Как называется учебный стенд?", "provider": "openrouter", **SETTINGS}


@pytest.fixture
def upstream(monkeypatch):
    received = []
    response = {"choices": [{"message": {"content": '{"ids":[1]}'}}]}

    def handle(request):
        assert request.method == "POST"
        assert str(request.url) == openrouter.ENDPOINT
        assert request.headers["authorization"] == "Bearer " + TOKEN
        assert "cookie" not in request.headers
        received.append(json.loads(request.content))
        return httpx.Response(200, json=response)

    monkeypatch.setattr(retrieval, "ai_on", False)
    monkeypatch.setattr(
        httpx.HTTPTransport, "handle_request", lambda self, request: handle(request)
    )
    return received


def test_private_by_default(student, upstream):
    c, cid = student
    process(c, send(c, cid, 5))
    url = f"courses/{cid}"
    assert (
        account("guest").post(url + "/questions", json=QUESTION, headers=HEADERS).status_code == 404
    )
    assert c.post(url + "/search", json=QUESTION, headers=HEADERS).status_code == 200
    for changes in (
        {"mode": "text"},
        {"provider": "local"},
        {"question": "Когда сдавать КТ-1?"},
        {"question": "Что требуется для КТ-2?"},
        {"lesson_ids": []},
    ):
        assert (
            c.post(url + "/questions", json=QUESTION | changes, headers=HEADERS).status_code == 200
        )
    for changes in (
        {"external_consent": False},
        {"external_consent": "true"},
        {"model": "vendor/paid"},
        {"model": "vendor/demo:free:online"},
        {"model": "https://example.org/a:free"},
    ):
        assert (
            c.post(url + "/questions", json=QUESTION | changes, headers=HEADERS).status_code == 422
        )
    assert c.post(url + "/questions", json=QUESTION).status_code == 422
    assert c.post("openrouter/check", json=SETTINGS).status_code == 422
    assert not upstream


def test_openrouter_evidence_and_history(student, upstream):
    c, cid = student
    process(c, send(c, cid, 5))
    data = c.post(f"courses/{cid}/questions", json=QUESTION, headers=HEADERS).json()
    assert (
        data["generated"]
        and data["provider"] == "openrouter"
        and data["model"] == "openrouter/free"
    )
    assert data["claims"][0]["citations"][0]["locator"]["page"] == 2
    assert "Зелёный" in data["answer"]
    assert TOKEN not in c.get(f"conversations/{data['conversation_id']}").text
    (payload,) = upstream
    assert payload["provider"]["require_parameters"]
    assert payload["response_format"]["type"] == "json_schema"
    user = json.loads(payload["messages"][1]["content"])
    assert user["question"] == QUESTION["question"] and set(user) == {"question", "sources"}
    assert 1 <= len(user["sources"]) <= 3
    assert user["sources"][0] == {
        "id": 1,
        "quote": data["claims"][0]["citations"][0]["quote"][:180],
    }
    assert all(set(s) == {"id", "quote"} and len(s["quote"]) <= 180 for s in user["sources"])
    assert "05_guidelines.pdf" not in str(payload)
    assert c.post(
        "openrouter/check", json=SETTINGS | {"model": "vendor/model:free"}, headers=HEADERS
    ).json() == {"ok": True, "model": "vendor/model:free"}
    assert "блокнот" in upstream[-1]["messages"][1]["content"]


@pytest.mark.parametrize("error", [401, 429, 503, 302, "bad-id", "tool", "timeout"])
def test_openrouter_fallback(student, upstream, monkeypatch, error):
    c, cid = student
    process(c, send(c, cid, 5))

    def fail(self, request):
        if error == "timeout":
            raise httpx.ReadTimeout(TOKEN)
        if isinstance(error, int):
            return httpx.Response(error, text=TOKEN, headers={"Location": "https://example.org"})
        msg = {"content": '{"ids":[99999]}'}
        if error == "tool":
            msg = {"content": '{"ids":[1]}', "tool_calls": [TOKEN]}
        return httpx.Response(200, json={"choices": [{"message": msg}]})

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", fail)
    data = c.post(f"courses/{cid}/questions", json=QUESTION, headers=HEADERS).json()
    assert data["status"] == "degraded" and not data["generated"]
    assert data["claims"] and "OpenRouter" in data["warnings"][0]
    assert TOKEN not in str(data)
    failed = c.post("openrouter/check", json=SETTINGS, headers=HEADERS)
    assert failed.status_code == 502 and TOKEN not in failed.text
