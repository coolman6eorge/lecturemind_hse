"""Два клиента одного профиля и малые граничные примеры. Исполняется только локально."""

import io
import os
import time
from pathlib import Path
from uuid import uuid4

import httpx

assert __debug__
root = "http://127.0.0.1:" + str(int(os.environ["LM_PORT"]))
version = httpx.get(root + "/health/ready", trust_env=False).raise_for_status().json()
assert version["demo"] and version["ok"]
print(version)


def session():
    c = httpx.Client(base_url=root + "/api/v1/", timeout=30, trust_env=False)
    c.post("sessions", json={"login": "student", "password": "student-demo"}).raise_for_status()
    return c


c = session()
old = session()


def get(path):
    return c.get(path).raise_for_status().json()


u = "courses/" + str(
    c.post("courses", json={"name": "Две вкладки " + uuid4().hex[:6], "semester": "2026"})
    .raise_for_status()
    .json()["id"]
)
c.put(u + "/trusted-authors", json={"chat_id": "7001", "author_id": "user1"}).raise_for_status()
out = []
for file, day in zip(
    sorted(Path("tests/fixtures/samples").glob("0[1-3]*")), ("15", "18", "19"), strict=True
):
    job = (
        c.post(u + "/sources", files={"file": (file.name, io.BytesIO(file.read_bytes()))})
        .raise_for_status()
        .json()
    )
    for _ in range(120):
        if get("jobs/" + str(job["job_id"]))["state"] == "succeeded":
            break
        time.sleep(0.25)
    else:
        raise TimeoutError()
    [task] = [r for r in get(u + "/assignments") if r["title"] == "КТ-4"]
    [other] = [r for r in old.get(u + "/assignments").json() if r["title"] == "КТ-4"]
    assert other["version"] == task["version"]
    current = get(u + "/calendar")
    assert [r["deadline"] for r in current] == out[-1:]
    value = "2026-12-" + day
    claim = next(r for r in task["claims"] if r["value"] == value)
    p = "claims/" + str(claim["id"]) + "/decisions"
    if not out:
        invalid = c.post(
            p,
            json={
                "version": task["version"],
                "action": "correct",
                "value": "2026-02-31",
                "reason": "Проверка календаря",
            },
        )
        assert invalid.status_code == 422
        assert get(u + "/calendar") == []
        print("AT-003 несуществующая дата 2026-02-31 отклонена, календарь пуст")
    ok = c.post(p, json={"version": task["version"], "action": "confirm"})
    stale = old.post(p, json={"version": other["version"], "action": "reject"})
    assert [ok.status_code, stale.status_code] == [200, 409] and stale.json()["code"] == "stale"
    [saved] = get(u + "/calendar")
    assert saved["deadline"] == value and saved["precision"] == "date"
    out.append(value)
    print("AT-005", file.name, task["version"], value, ok.status_code, stale.status_code)
assert [r["details"]["value"] for r in get("assignments/" + str(task["id"]) + "/history")] == out
for q in [
    "Когда сдавать видео?",
    "Когда сдавать КТ-4?",
    "Что нужно для КТ-4?",
    "Как отправить видео защиты?",
]:
    r = c.post(u + "/questions", json={"question": q}).raise_for_status().json()
    print(q, r["status"], r["answer"])
    if q == "Когда сдавать видео?":
        assert r["status"] == "insufficient_evidence"
    if q == "Как отправить видео защиты?":
        assert (
            "личные сообщения" in r["answer"]
            and r["claims"][0]["citations"][0]["locator"]["message_id"] == 104
        )
    if q == "Что нужно для КТ-4?":
        assert r["status"] == "insufficient_evidence" and "15.12" not in r["answer"]
    if q == "Когда сдавать КТ-4?":
        assert "19" in r["answer"]
for count, code in [(100, 201), (101, 422)]:
    result = c.post(
        "imports",
        json={
            "course_id": int(u.split("/")[1]),
            "items": [{"name": f"file{i}.txt", "size": 1} for i in range(count)],
        },
    )
    assert result.status_code == code
    print("Лимит партии", count, code)
r = c.post("imports", json={"items": [{"name": "size.mp4", "size": 32 * 1024**3 + 1}]})
assert r.status_code == 413
print("32 ГиБ + 1 байт", r.status_code)
for client in [c, old]:
    client.delete("sessions/current").raise_for_status()
print("PASS")
