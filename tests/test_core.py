import json
from io import BytesIO
from pathlib import Path
from uuid import uuid4
from zipfile import ZipFile

import pytest
from fastapi.testclient import TestClient

from lecturemind.api import app
from lecturemind.db import engine, rows
from lecturemind.schedule import group, infer
from lecturemind.seed import seed
from lecturemind.worker import tick

fixtures = Path("tests/fixtures")
samples = sorted((fixtures / "samples").glob("*"))


def account(login="student"):
    client = TestClient(app, base_url="http://testserver/api/v1/")
    resp = client.post("sessions", json={"login": login, "password": login + "-demo"})
    assert resp.status_code == 200, resp.text
    return client


@pytest.fixture()
def student():
    seed()
    c = account()
    cid = c.post("courses", json={"name": uuid4().hex, "semester": "Осень 2026"}).json()["id"]
    yield c, cid
    with engine.begin() as db:
        rows(db, "DELETE FROM courses WHERE id=:c", c=cid)


def send(c, cid, n, **kw):
    p = samples[n - 1]
    result = c.post(f"courses/{cid}/sources", files={"file": (p.name, p.read_bytes())}, **kw)
    assert result.status_code == 202, result.text
    return result.json()


def process(c, upload):
    for _ in range(100):
        if not tick():
            break
    j = c.get("jobs/" + str(upload["job_id"])).json()
    assert j["state"] == "succeeded", j
    return c.get(f"sources/{upload['source_id']}/fragments").json()


def test_archive(student):
    c, cid = student
    data = send(c, cid, 1)
    f = process(c, data)
    assert len(f) == 7 and f[3]["locator"]["reply_to"] == 103
    url = f"courses/{cid}"
    assert (
        c.put(url + "/trusted-authors", json={"chat_id": "7001", "author_id": "user1"}).status_code
        == 200
    )
    tasks = c.get(url + "/assignments").json()
    expected = json.loads((fixtures / "expected.json").read_text())["cases"][0]
    for key, value in expected["dates"].items():
        claim = next(a for a in tasks if a["title"] == key)["claims"][0]
        assert claim["value"] == value
        ev = claim["evidence"][0]
        assert ev["trusted"] and key in ev["quote"]
        assert (
            c.get(f"fragments/{ev['fragment_id']}/context").json()["locator"]["message_id"] == 101
        )
    assert send(c, cid, 1)["job_id"] == data["job_id"]
    assert c.post(url + "/sources", files={"file": ("bad.zip", b"incorrect")}).status_code == 422
    assert len(c.get(url + "/sources").json()) == 1
    assert account("guest").get(url).status_code == 404


def test_retry_telegram_with_attachments(student):
    c, cid = student
    buf = BytesIO()
    with ZipFile(buf, "w") as z:
        z.writestr("Export/files/архив.zip", b"PK\x03\x04")
        z.writestr("__MACOSX/Export/files/._архив.zip", b"metadata")
        z.writestr(
            "Export/messages.html",
            '<div class="message default" id="message53"><div class="body">'
            '<div class="date" title="3 декабря 2026, 12:34:56"></div>'
            '<div class="from_name">Преподаватель</div>'
            '<div class="text">КТ-1 сдайте завтра.</div></div></div>',
        )
    body = buf.getvalue()
    name = "Чат.zip"
    opts = {"course_id": cid, "items": [{"name": name, "size": len(body)}]}
    batch = c.post("imports", json=opts).json()
    base = f"imports/{batch['id']}"
    target = f"{base}/items/{batch['items'][0]['id']}"
    assert c.put(target, files={"file": (name, b"!" * len(body))}).status_code == 422
    failed = c.post(base + "/complete").json()["items"][0]
    assert failed["state"] == "failed" and failed["reason"]
    upload = c.put(target, files={"file": (name, body)})
    assert upload.status_code == 202
    (fragment,) = process(c, upload.json())
    assert fragment["locator"]["message_id"] == 53
    (item,) = c.get(base).json()["items"]
    assert item["state"] == "accepted" and item["reason"] == item["options"]["rule"]
    assert len(c.get(f"courses/{cid}/sources").json()) == 1
    (task,) = c.get(f"courses/{cid}/assignments").json()
    assert task["deadline"] is None
    assert task["claims"][0]["value"] == "2026-12-04"


def test_three(student):
    c, cid = student
    paths = sorted((fixtures / "batch/A").glob("*.mp4"))[:3]
    b = c.post(
        "imports",
        json={
            "course_id": cid,
            "items": [{"name": f.name, "size": f.stat().st_size} for f in paths],
        },
    ).json()
    for item, f in zip(b["items"], paths, strict=True):
        assert (
            c.put(
                f"imports/{b['id']}/items/{item['id']}", files={"file": (f.name, f.read_bytes())}
            ).status_code
            == 202
        )
    assert c.post(f"imports/{b['id']}/complete").json()["completed"]
    assert [a["day"] for a in c.get(f"courses/{cid}/lessons").json()] == [
        "2026-09-08",
        "2026-09-15",
        "2026-09-22",
    ]


@pytest.mark.parametrize(
    "name,day,clock",
    [
        ("2026-12-15 193910.mp4", "2026-12-15", "19:39:10"),
        ("25.10.2026 10.02.mp4", "2026-10-25", "10:02:00"),
        ("GMT20261103-164651_Recording.mp4", "2026-11-03", "19:46:51"),
        ("2025-11-31.mp4", None, None),
        ("2026-09-30.mp4", "2026-09-30", None),
    ],
)
def test_date(name, day, clock):
    r = infer(name)
    assert r["day"] == day and r["clock"] == clock
    assert group("Meeting part2.mp4") == ("meeting", 2)
