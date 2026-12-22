"""Живой запрос через HTTP. Только синтетическая дисциплина."""

import os
import sys
import time
from pathlib import Path
from urllib.parse import urlparse
from uuid import uuid4

import httpx

base = os.getenv("BASE_URL", "http://127.0.0.1:8080")
assert urlparse(base).hostname in ("127.0.0.1", "localhost")
with httpx.Client(base_url=base, timeout=20) as client:
    health = client.get("/health/ready").raise_for_status().json()
    print(health)
    assert health["ok"] and health["demo"]
    if version := os.getenv("EXPECT_VERSION"):
        assert health["version"] == version
    api = "/api/v1"
    client.post(
        api + "/sessions", json={"login": "student", "password": "student-demo"}
    ).raise_for_status()
    demo = "--demo" in sys.argv
    name = "НИС · учебный пример" if demo else "Проверка " + uuid4().hex[:8]
    c = None
    if demo:
        offset = 0
        while (
            rows := client.get(api + "/courses", params={"offset": offset})
            .raise_for_status()
            .json()
        ):
            c = next((x for x in rows if x["name"] == name and x["semester"] == "2026"), None)
            if c or len(rows) < 100:
                break
            offset += len(rows)
    if not c:
        c = (
            client.post(api + "/courses", json={"name": name, "semester": "2026"})
            .raise_for_status()
            .json()
        )
    print(name, c["id"])
    url = api + "/courses/" + str(c["id"])
    f = next(Path("tests/fixtures/samples").glob("01*"))
    result = client.post(url + "/sources", files={"file": (f.name, f.read_bytes())})
    assert result.status_code == 202, result.text
    for _ in range(60):
        job = client.get(result.json()["url"]).raise_for_status().json()
        if job["state"] in ("failed", "succeeded"):
            break
        time.sleep(0.5)
    assert job["state"] == "succeeded", job
    items = client.get(url + "/assignments").raise_for_status().json()
    fact = next(a for a in items if a["title"] == "КТ-4")["claims"][0]
    assert fact["value"] == "2026-12-15" and fact["evidence"][0]["locator"]["message_id"] == 101
    again = client.post(url + "/sources", files={"file": (f.name, f.read_bytes())})
    assert again.json()["job_id"] == job["id"]
    bad = client.post(url + "/sources", files={"file": ("err.zip", b"incomplete")})
    assert bad.status_code == 422 and bad.json()["code"] == "archive"
    print(
        "КТ-4",
        fact["value"],
        "из 101. Повтор без новой задачи. Ошибка ZIP",
        bad.status_code,
        "PASS",
    )
