"""API, очередь и PostgreSQL работают совместно. Подменён только сетевой транспорт."""

import json

import httpx
import pytest
import test_core
from fastapi.testclient import TestClient
from test_core import account, process, send

from lecturemind import ai, check_models, openrouter, providers
from lecturemind.api import app
from lecturemind.db import engine, rows

student = test_core.student
TOKEN = "temporary-test-token"
MODEL = "vendor/example:free"
QUESTION = {"question": "Как называется учебный стенд?"}
TRANSCRIPT = "Для КТ-1 обязательно разработайте схему."


def reply(body):
    if "input" in body:
        return {"data": [{"index": i, "embedding": [1.0] * 384} for i in range(len(body["input"]))]}
    if "response_format" not in body:
        content = TRANSCRIPT
    else:
        schema = body["response_format"]["json_schema"]
        assert schema["strict"]
        if schema["name"] == "source_analysis":
            sources = json.loads(body["messages"][1]["content"])["sources"]
            evidence = [s["id"] for group in sources for s in group if s["text"] == TRANSCRIPT]
            content = json.dumps(
                {
                    "summary": [1],
                    "evidence": evidence,
                }
            )
        else:
            assert schema["name"] == "selected_evidence"
            content = '{"ids":[1]}'
    return {"choices": [{"message": {"content": content}}]}


@pytest.fixture
def upstream(monkeypatch):
    received = []
    monkeypatch.setenv("LM_LLM_PROVIDER", "openrouter")
    monkeypatch.setenv("OPENROUTER_API_KEY", TOKEN)
    monkeypatch.setenv("OPENROUTER_MODEL", MODEL)
    # Даже с установленным локальным профилем провайдер выбирается централизованно.
    monkeypatch.setenv("LM_AI", "1")

    def never_local(*args):
        pytest.fail("Локальная модель вызвана в режиме OpenRouter")

    def handle(self, request):
        body = json.loads(request.content)
        assert request.method == "POST"
        assert str(request.url) == openrouter.BASE + (
            "embeddings" if "input" in body else "chat/completions"
        )
        assert request.headers["authorization"] == "Bearer " + TOKEN
        assert "cookie" not in request.headers and TOKEN not in str(body)
        received.append(body)
        return httpx.Response(200, json=reply(body))

    for func in ["transcribe", "generate", "embed"]:
        monkeypatch.setattr(ai, func, never_local)
    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", handle)
    return received


def test_private_by_default(student, monkeypatch):
    monkeypatch.setenv("OPENROUTER_API_KEY", TOKEN)
    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", lambda *_: pytest.fail("Сеть"))
    c, cid = student
    assert c.get("me").json()["llm_provider"] == "off"
    process(c, send(c, cid, 5))
    result = c.post(f"courses/{cid}/questions", json=QUESTION, headers={"X-OpenRouter-Key": TOKEN})
    assert result.json()["claims"] and not result.json()["generated"]
    assert c.post("openrouter/check", json={}).status_code in (404, 405)
    with pytest.raises(SystemExit, match="LM_LLM_PROVIDER"):
        check_models.check(probe=True)
    with pytest.raises(openrouter.Unavailable):
        openrouter.post("chat/completions", {"model": MODEL})


@pytest.mark.parametrize(
    "name,value",
    [
        ("LM_LLM_PROVIDER", "other"),
        ("OPENROUTER_API_KEY", ""),
        ("OPENROUTER_MODEL", "vendor/paid"),
        ("OPENROUTER_AUDIO_MODEL", "https://host/name:free"),
        ("OPENROUTER_EMBEDDING_MODEL", "vendor/test:free:online"),
        ("LM_LOCAL_MEDIA", "2"),
    ],
)
def test_bad_server_environment(upstream, monkeypatch, name, value):
    monkeypatch.setenv(name, value)
    with pytest.raises(ValueError, match=name), TestClient(app):
        pytest.fail("Некорректная конфигурация принята при старте")
    assert not upstream


def test_server_only(student, upstream):
    c, cid = student
    config = openrouter.settings()
    assert TOKEN not in repr(config)
    info = c.get("me")
    assert info.json()["llm_provider"] == "openrouter" and TOKEN not in info.text
    assert (
        info.json()["asr_provider"] == "openrouter" and info.json()["embedding_provider"] == "off"
    )
    url = f"courses/{cid}/questions"
    assert c.post(url, json=QUESTION).json()["status"] == "insufficient_evidence"
    process(c, send(c, cid, 5))
    upstream.clear()
    assert account("guest").post(url, json=QUESTION).status_code == 404
    for changes in ({"provider": "local"}, {"model": MODEL}, {"external_consent": True}):
        assert c.post(url, json=QUESTION | changes).status_code == 422
    for changes in ({"mode": "text"}, {"lesson_ids": []}):
        assert c.post(url, json=QUESTION | changes).status_code == 200
    assert not upstream
    check_models.check()
    assert not upstream
    check_models.check(probe=True)
    assert len(upstream) == 1 and "яблоко" in upstream[0]["messages"][1]["content"]


def test_openrouter_evidence_and_history(student, upstream):
    c, cid = student
    process(c, send(c, cid, 5))
    url = f"courses/{cid}"
    data = c.post(url + "/questions", json=QUESTION, headers={"X-OpenRouter-Key": "wrong"}).json()
    assert data["generated"] and data["provider"] == "openrouter" and data["model"] == MODEL
    assert data["claims"][0]["citations"][0]["locator"]["page"] == 2
    assert "Зелёный" in data["answer"]
    assert TOKEN not in c.get(f"conversations/{data['conversation_id']}").text
    analysis, payload = upstream
    assert analysis["response_format"]["json_schema"]["name"] == "source_analysis"
    assert (
        payload["provider"]["require_parameters"] and payload["model"] == analysis["model"] == MODEL
    )
    user = json.loads(payload["messages"][1]["content"])
    assert user["question"] == QUESTION["question"] and set(user) == {"question", "sources"}
    assert 1 <= len(user["sources"]) <= 3
    assert user["sources"][0] == {
        "id": 1,
        "quote": data["claims"][0]["citations"][0]["quote"][:180],
    }
    assert "05_guidelines.pdf" not in str(upstream)
    assert c.post(url + "/search", json=QUESTION).json()["provider"] == "openrouter"
    assert len(upstream) == 3


def test_deadline_and_channel(student, upstream):
    c, cid = student
    url = f"courses/{cid}"
    process(c, send(c, cid, 1))
    c.put(url + "/trusted-authors", json={"chat_id": "7001", "author_id": "user1"})
    for question in ("Когда сдавать КТ-1?", "Куда сдавать видео?"):
        result = c.post(url + "/questions", json={"question": question}).json()
        assert result["generated"] and result["provider"] == "openrouter"
        assert result["claims"][0]["citations"]
    assert len(upstream) == 3


def test_media_to_lesson_and_requirement(student, upstream, monkeypatch):
    c, cid = student
    monkeypatch.setenv("OPENROUTER_AUDIO_MODEL", "vendor/audio:free")
    url = f"courses/{cid}"
    upload = c.post(
        url + "/sources",
        files={"file": ("Лекция 2026-12-01 100000.mp4", test_core.samples[5].read_bytes())},
    ).json()
    fragments = process(c, upload)
    assert fragments[0]["locator"]["model"] == "vendor/audio:free"
    assert upstream[0]["messages"][1]["content"][0]["type"] == "input_audio"
    assert upstream[-1]["model"] == MODEL
    lesson = c.get(url + "/lessons").json()[0]
    summary = c.get(f"lessons/{lesson['id']}").json()["summary"]
    assert summary[0]["quote"] == TRANSCRIPT and summary[0]["locator"]["summary_rank"] == 0
    answer = c.post(url + "/questions", json={"question": "Что требуется для КТ-1?"}).json()
    assert answer["generated"] and TRANSCRIPT in answer["answer"]


def test_remote_embeddings(student, upstream, monkeypatch):
    c, cid = student
    monkeypatch.setenv("OPENROUTER_EMBEDDING_MODEL", "vendor/vector:free")
    upload = send(c, cid, 5)
    process(c, upload)
    with engine.begin() as db:
        models = rows(
            db, "SELECT DISTINCT model FROM fragments WHERE source_id=:id", id=upload["source_id"]
        )
    assert models == [{"model": "vendor/vector:free"}]
    assert c.post(f"courses/{cid}/questions", json=QUESTION).json()["generated"]
    assert [r["model"] for r in upstream] == ["vendor/vector:free", MODEL] * 2


def test_local_media_explicit(upstream, monkeypatch):
    monkeypatch.setenv("LM_LOCAL_MEDIA", "1")
    assert openrouter.settings().embedding_provider == openrouter.settings().asr_provider == "local"
    assert providers.generate("Вопрос", {"a": "ответ"}) == ["a"]
    monkeypatch.setenv("LM_AI", "0")
    with pytest.raises(ValueError, match="LM_LOCAL_MEDIA"):
        openrouter.settings()


def test_whisper_is_local_and_only_text_uses_deepseek(upstream, monkeypatch):
    monkeypatch.setenv("LM_LOCAL_MEDIA", "asr")
    monkeypatch.setenv("OPENROUTER_MODEL", openrouter.DEEPSEEK)
    monkeypatch.setenv("OPENROUTER_ALLOW_PAID_DEEPSEEK", "1")
    monkeypatch.setenv("OPENROUTER_AUDIO_MODEL", "vendor/audio:free")
    cfg = openrouter.settings()
    assert cfg.asr_provider == "local" and cfg.audio_model == ai.ASR_MODEL
    assert cfg.embedding_provider == "off"
    monkeypatch.setattr(ai, "transcribe", lambda *args: iter([(1000, 1000, [])]))
    assert list(providers.transcribe(test_core.samples[5], "ru", 0, lambda: False)) == [
        (1000, 1000, [])
    ]
    with pytest.raises(openrouter.Unavailable):
        openrouter.post("chat/completions", {"model": "vendor/audio:free"})
    assert not upstream
    assert providers.generate("Вопрос", {"1": "ответ"}) == ["1"]
    assert len(upstream) == 1 and upstream[0]["model"] == openrouter.DEEPSEEK
    monkeypatch.setenv("LM_AI", "0")
    with pytest.raises(ValueError, match="LM_LOCAL_MEDIA"):
        openrouter.settings()


@pytest.mark.parametrize("error", [401, 429, 503, 302, "bad-id", "tool", "timeout"])
def test_openrouter_fallback(student, upstream, monkeypatch, error):
    c, cid = student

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
    upload = send(c, cid, 5)
    process(c, upload)
    job = c.get(f"jobs/{upload['job_id']}").json()
    assert "OpenRouter" in job["error"] and TOKEN not in str(job)
    data = c.post(f"courses/{cid}/questions", json=QUESTION).json()
    assert data["status"] == "degraded" and not data["generated"]
    assert data["claims"] and "OpenRouter" in data["warnings"][0]
    assert TOKEN not in str(data)


def test_fallback_skips_cancelled_deadlines(student, upstream, monkeypatch):
    c, cid = student
    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", lambda *_: httpx.Response(429))
    text = "КТ-2 сдавать 12.11.2026 не нужно. КТ-3 отменена, старый срок 12.12.2026."
    upload = c.post(f"courses/{cid}/sources", files={"file": ("Отмена.txt", text.encode())}).json()
    process(c, upload)
    assert c.get(f"courses/{cid}/assignments").json() == []


@pytest.mark.parametrize("index", range(3), ids=["algorithms", "databases", "design"])
def test_russian_announcement_dates(student, upstream, index):
    from lecturemind import examples
    from scripts.demo_ru import verified_claims

    c, cid = student
    example = examples.EXAMPLES[index]
    url = f"courses/{cid}"
    c.put(
        url + "/trusted-authors", json={"chat_id": example.chat_id, "author_id": example.author_id}
    ).raise_for_status()
    name = example.files[0]
    content = examples._path(example.name, name).read_bytes()
    upload = c.post(url + "/sources", files={"file": (name, content)}).json()
    process(c, upload)
    tasks = c.get(url + "/assignments").json()
    assert len(verified_claims(example.slug, upload["source_id"], tasks)) == 4
    assert c.get(url + "/calendar").json() == []
    answer = c.post(url + "/questions", json={"question": "Когда сдавать КТ-1?"}).json()
    assert answer["generated"] and answer["claims"][0]["citations"][0]["locator"]["message_id"] == 2
    assert [r["response_format"]["json_schema"]["name"] for r in upstream] == [
        "source_analysis",
        "selected_evidence",
    ]


def test_deepseek_needs_explicit_server_approval(upstream, monkeypatch):
    monkeypatch.setenv("OPENROUTER_MODEL", openrouter.DEEPSEEK)
    with pytest.raises(ValueError, match="OPENROUTER_MODEL"):
        openrouter.settings()
    monkeypatch.setenv("OPENROUTER_ALLOW_PAID_DEEPSEEK", "1")
    assert providers.generate("Вопрос", {"1": "ответ"}) == ["1"]
    assert upstream[0]["model"] == "deepseek/deepseek-v4.1-flash-1214"
    assert upstream[0]["reasoning"] == {"effort": "none"}
    monkeypatch.setenv("OPENROUTER_MODEL", "deepseek/another-model")
    with pytest.raises(ValueError, match="OPENROUTER_MODEL"):
        openrouter.settings()
    monkeypatch.setenv("OPENROUTER_MODEL", openrouter.FREE)
    assert openrouter.settings().llm_model == openrouter.FREE
    monkeypatch.setenv("OPENROUTER_AUDIO_MODEL", openrouter.DEEPSEEK)
    with pytest.raises(ValueError, match="OPENROUTER_AUDIO_MODEL"):
        openrouter.settings()


def test_deepseek_recovers_once_after_token_limit(student, upstream, monkeypatch):
    c, cid = student
    monkeypatch.setenv("OPENROUTER_MODEL", openrouter.DEEPSEEK)
    monkeypatch.setenv("OPENROUTER_ALLOW_PAID_DEEPSEEK", "1")
    original = reply

    def exhausted(body):
        if len(upstream) == 1:
            return {"choices": [{"finish_reason": "length", "message": {"content": None}}]}
        return original(body)

    monkeypatch.setattr("test_openrouter.reply", exhausted)
    upload = send(c, cid, 1)
    fragments = process(c, upload)
    assert len(upstream) == 2
    assert all(req["reasoning"] == {"effort": "none"} for req in upstream)
    assert upstream[0]["messages"][1] == upstream[1]["messages"][1]
    assert upstream[0]["messages"][0] != upstream[1]["messages"][0]
    assert c.get(f"jobs/{upload['job_id']}").json()["error"] is None
    assert fragments[0]["locator"]["summary_rank"] == 0


@pytest.mark.parametrize("bad", [None, "{}", '{"summary":[],"evidence":[901]}', '{"summary":['])
def test_bad_middle_batch_does_not_disable_later_batches(student, upstream, monkeypatch, bad):
    c, cid = student
    monkeypatch.setattr("lecturemind.analysis.BATCH_SIZE", 3)
    original = reply

    def broken(body):
        if len(upstream) in (2, 3):
            return {"choices": [{"message": {"content": bad}}]}
        return original(body)

    monkeypatch.setattr("test_openrouter.reply", broken)
    upload = send(c, cid, 1)
    fragments = process(c, upload)
    assert len(upstream) == 4 and all("reasoning" not in req for req in upstream)
    assert fragments[0]["locator"]["summary_rank"] == 0
    assert fragments[-1]["locator"]["summary_rank"] == 1
    job = c.get(f"jobs/{upload['job_id']}").json()
    assert "3 из 7" in job["error"] and job["state"] == "succeeded"
    with engine.begin() as db:
        (step,) = rows(
            db, "SELECT stats FROM steps WHERE job_id=:j AND step='extract'", j=job["id"]
        )
    assert step["stats"]["fallback_fragments"] == 3


@pytest.mark.parametrize("error", [401, 429, 503, "refusal", "tool_calls"])
def test_no_extra_requests_after_provider_rejection(student, upstream, monkeypatch, error):
    c, cid = student
    monkeypatch.setattr("lecturemind.analysis.BATCH_SIZE", 3)

    def rejected(self, request):
        upstream.append(request)
        if isinstance(error, int):
            return httpx.Response(error)
        message = {"content": '{"summary":[1],"evidence":[]}', error: "blocked"}
        return httpx.Response(200, json={"choices": [{"message": message}]})

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", rejected)
    upload = send(c, cid, 1)
    process(c, upload)
    assert len(upstream) == 1
    assert "7 из 7" in c.get(f"jobs/{upload['job_id']}").json()["error"]


def test_cancellation_prevents_billable_repair(student, upstream, monkeypatch):
    from lecturemind import worker

    c, cid = student
    upload = send(c, cid, 1)
    path = f"jobs/{upload['job_id']}"

    def cancel(body):
        c.post(path + "/cancel").raise_for_status()
        return {"choices": [{"finish_reason": "length", "message": {"content": None}}]}

    monkeypatch.setattr("test_openrouter.reply", cancel)
    assert worker.tick()
    assert len(upstream) == 1
    assert c.get(path).json()["state"] == "cancelled"
