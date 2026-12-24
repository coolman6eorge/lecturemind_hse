"""Повторный анализ ранее опубликованного Telegram-экспорта без внешней сети."""

from concurrent.futures import ThreadPoolExecutor
from unittest.mock import Mock

import pytest
import test_core
from test_core import account, process, send

from lecturemind import materials, openrouter, worker
from lecturemind.db import engine, rows

student = test_core.student


@pytest.fixture
def degraded(student, monkeypatch):
    c, cid = student
    monkeypatch.setenv("LM_LLM_PROVIDER", "openrouter")
    monkeypatch.setenv("OPENROUTER_API_KEY", "synthetic-token")
    monkeypatch.setattr(openrouter, "post", lambda *_: pytest.fail("Запрос к сети"))
    unavailable = openrouter.Unavailable("Ответ OpenRouter не прошёл проверку формата.")
    monkeypatch.setattr(openrouter, "structured", Mock(side_effect=unavailable))
    upload = send(c, cid, 1)
    fragments = process(c, upload)
    path = f"jobs/{upload['job_id']}"
    assert "правилами" in c.get(path).json()["error"]
    assert c.get(path).json()["analysis_fallback"]
    assert c.get(f"courses/{cid}/sources").json()[0]["analysis_fallback"]
    remote = Mock(return_value={"summary": [1], "evidence": []})
    monkeypatch.setattr(openrouter, "structured", remote)
    return c, f"courses/{cid}", upload, path, fragments, remote


def test_retry_existing_import_preserves_decisions_and_citations(degraded):
    c, course, upload, path, fragments, remote = degraded
    tasks = c.get(course + "/assignments").json()
    task = next(item for item in tasks if item["title"] == "КТ-1")
    claim = task["claims"][0]
    c.post(
        f"claims/{claim['id']}/decisions", json={"version": task["version"], "action": "confirm"}
    ).raise_for_status()
    calendar = c.get(course + "/calendar").json()
    assert calendar[0]["deadline"] == claim["value"]
    with ThreadPoolExecutor(2) as pool:
        replies = list(pool.map(lambda client: client.post(path + "/retry"), [c, account()]))
    assert sorted(r.status_code for r in replies) == [200, 409]
    queued = c.get(path).json()
    assert queued["state"] == "queued" and queued["step"] == "extract"
    assert queued["finished"] is None and queued["error"] is None
    assert c.get(course + "/sources").json()[0]["status"] == "ready"
    assert c.get(course + "/calendar").json() == calendar
    remote.assert_not_called()
    result = process(c, upload)
    remote.assert_called_once()
    assert [f["id"] for f in result] == [f["id"] for f in fragments]
    assert result[0]["locator"]["summary_rank"] == 0
    assert not c.get(path).json()["error"]
    assert c.post(path + "/retry").status_code == 409
    assert not c.get(path).json()["analysis_fallback"]
    assert c.get(course + "/calendar").json() == calendar
    tasks_after = c.get(course + "/assignments").json()
    assert [a["id"] for a in tasks_after] == [a["id"] for a in tasks]
    (confirmed,) = c.get(f"assignments/{task['id']}").json()["claims"]
    assert confirmed["id"] == claim["id"] and confirmed["state"] == "confirmed"
    (citation,) = confirmed["evidence"]
    assert citation["fragment_id"] == claim["evidence"][0]["fragment_id"]
    assert citation["quote"] == claim["evidence"][0]["quote"]


def test_retry_requires_owner_and_active_provider(degraded, monkeypatch):
    c, _, upload, path, _, remote = degraded
    assert account("guest").post(path + "/retry").status_code == 404
    with monkeypatch.context() as context:
        context.setenv("LM_LLM_PROVIDER", "local")
        assert c.post(path + "/retry").status_code == 409
    with engine.begin() as db:
        rows(db, "UPDATE jobs SET error='Нет векторов' WHERE id=:j", j=upload["job_id"])
    assert c.post(path + "/retry").status_code == 409
    remote.assert_not_called()


def test_legacy_warning_can_be_retried(degraded):
    c, _, upload, path, _, remote = degraded
    old = "Ответ OpenRouter не прошёл проверку формата. Материал дополнительно разобран правилами."
    with engine.begin() as db:
        rows(db, "UPDATE jobs SET error=:w WHERE id=:j", j=upload["job_id"], w=old)
    assert c.get(path).json()["analysis_fallback"]
    assert c.post(path + "/retry").json()["step"] == "extract"
    process(c, upload)
    assert c.get(path).json()["error"] is None
    remote.assert_called_once()


def test_fallback_matches_only_affected_source_in_lesson_and_import(degraded):
    c, course, upload, path, _, _ = degraded
    cid = c.get(course).json()["id"]
    video = send(c, cid, 7)
    process(c, video)
    lid = c.get(course + "/lessons").json()[0]["id"]
    c.put(f"sources/{upload['source_id']}/links", json={"lesson_ids": [lid]}).raise_for_status()
    batch = f"imports/{upload['batch_id']}"
    lesson = f"lessons/{lid}"
    expected = {upload["job_id"]: True, video["job_id"]: False}
    for data in (c.get(course + "/sources").json(), c.get(lesson).json()["sources"]):
        assert {r["job_id"]: r["analysis_fallback"] for r in data} == expected
    assert c.get(batch).json()["items"][0]["analysis_fallback"]
    c.post(path + "/retry").raise_for_status()
    assert not c.get(batch).json()["items"][0]["analysis_fallback"]
    assert not any(r["analysis_fallback"] for r in c.get(lesson).json()["sources"])


def test_retry_rechecks_warning_if_another_transaction_changed_it(degraded, monkeypatch):
    c, _, _, path, _, remote = degraded
    read_job = materials.job

    def changed(db, user, jid):
        snapshot = read_job(db, user, jid)
        assert snapshot["analysis_fallback"]
        with engine.begin() as other:
            rows(other, "UPDATE jobs SET error='Нет векторов' WHERE id=:j", j=jid)
        return snapshot

    monkeypatch.setattr(materials, "job", changed)
    assert c.post(path + "/retry").status_code == 409
    assert c.get(path).json()["error"] == "Нет векторов"
    remote.assert_not_called()


def test_cancel_and_failure_keep_material_published(degraded):
    c, course, upload, path, fragments, remote = degraded
    destination = c.post("courses", json={"name": "Другой курс", "semester": "Весна"}).json()
    sid = upload["source_id"]
    try:
        assert c.post(path + "/retry").status_code == 200
        job = worker.claim()
        assert job["id"] == upload["job_id"]
        move = {"course_id": destination["id"], "lesson_ids": []}
        assert c.put(f"sources/{sid}/links", json=move).status_code == 409
        assert c.post(path + "/cancel").json()["state"] == "cancelled"
        worker.process(job)
        assert c.get(course + "/sources").json()[0]["status"] == "ready"
        assert c.post(path + "/retry").json()["step"] == "extract"
        worker.fail(worker.claim(), "Тестовый сбой", False)
        assert c.get(path).json()["state"] == "failed"
        assert c.get(course + "/sources").json()[0]["status"] == "ready"
        assert c.get(f"sources/{sid}/fragments").json() == fragments
        remote.assert_not_called()
        assert c.post(path + "/retry").json()["step"] == "extract"
        process(c, upload)
        remote.assert_called_once()
    finally:
        with engine.begin() as db:
            rows(db, "DELETE FROM courses WHERE id=:c", c=destination["id"])
