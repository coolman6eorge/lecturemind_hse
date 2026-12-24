"""Возобновление расшифровки MP4 после неполного ответа. Сетевой транспорт подменён."""

import hashlib

import test_core
from test_core import process, send

from lecturemind import openrouter, remote_media, worker
from lecturemind.db import engine, rows

student = test_core.student


def test_audio_retry_resumes_at_first_unfinished_window(student, monkeypatch):
    c, cid = student
    monkeypatch.setenv("LM_LLM_PROVIDER", "openrouter")
    monkeypatch.setenv("OPENROUTER_API_KEY", "synthetic-token")
    audio_model = "example/listen:free"
    monkeypatch.setenv("OPENROUTER_AUDIO_MODEL", audio_model)
    monkeypatch.setattr(remote_media, "WINDOW_MS", 5000)
    sent = []
    restored = False
    quotes = ["КТ-1 сдайте до 17.11.2026.", "КТ-2 сдайте до 18.11.2026."]

    def respond(endpoint, body):
        assert endpoint == "chat/completions"
        if body["model"] != audio_model:
            content = '{"summary":[1,2],"evidence":[1,2]}'
        else:
            parts = body["messages"][-1]["content"]
            wav = next(p["input_audio"]["data"] for p in parts if p["type"] == "input_audio")
            sent.append(hashlib.sha256(wav.encode()).digest())
            if len(sent) > 1 and not restored:
                # Частичный текст нельзя сохранить даже при наличии правдоподобного срока.
                return {
                    "choices": [
                        {"finish_reason": "length", "message": {"content": "КТ-3 сдайте завтра"}}
                    ]
                }
            content = quotes[1] if restored else quotes[0]
        return {"choices": [{"finish_reason": "stop", "message": {"content": content}}]}

    monkeypatch.setattr(openrouter, "post", respond)
    upload = send(c, cid, 6)
    jid = upload["job_id"]
    path = f"jobs/{jid}"
    for _ in range(3):
        assert worker.tick()
        job = c.get(path).json()
        assert job["step"] == "parse" and job["offset_ms"] == 5000
        if job["state"] == "failed":
            break
        assert job["state"] == "retry_wait"
        with engine.begin() as db:
            rows(db, "UPDATE jobs SET available=now() WHERE id=:j AND state='retry_wait'", j=jid)

    assert job["state"] == "failed" and job["error"]
    source = c.get(f"courses/{cid}/sources").json()[0]
    item = c.get(f"imports/{upload['batch_id']}").json()["items"][0]
    assert all(r["offset_ms"] == 5000 and r["duration_ms"] == 8380 for r in (item, source))
    (saved,) = c.get(f"sources/{upload['source_id']}/fragments").json()
    assert saved["text"] == quotes[0]
    restored = True
    queued = c.post(path + "/retry").raise_for_status().json()
    assert queued["state"] == "queued" and queued["offset_ms"] == 5000
    fragments = process(c, upload)
    assert sent.count(sent[0]) == 1 and sent[-1] == sent[1]
    assert fragments[0]["id"] == saved["id"]
    assert [f["text"] for f in fragments] == quotes
    assert [(f["locator"]["start_ms"], f["locator"]["end_ms"]) for f in fragments] == [
        (0, 5000),
        (5000, 8380),
    ]
    done = c.get(path).json()
    assert done["offset_ms"] == 8380 and done["error"] is None
    assert c.get(f"courses/{cid}/sources").json()[0]["status"] == "ready"
    tasks = c.get(f"courses/{cid}/assignments").json()
    assert [a["title"] for a in tasks] == ["КТ-1", "КТ-2"]
    for task, fragment in zip(tasks, fragments, strict=True):
        (claim,) = task["claims"]
        (citation,) = claim["evidence"]
        assert citation["fragment_id"] == fragment["id"]
        assert citation["quote"] == fragment["text"]
