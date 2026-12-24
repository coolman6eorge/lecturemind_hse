"""Архив курса меняет видимость в интерфейсе, сохраняя исходные данные."""

from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import test_examples
from fastapi.testclient import TestClient
from test_core import account, process, send

from lecturemind import catalog, worker
from lecturemind.api import app
from lecturemind.db import engine, first

owner = test_examples.owner


def create(c):
    return c.post("courses", json={"name": uuid4().hex, "semester": "Весна"}).json()


def change(c, cid, archived):
    return c.put(f"courses/{cid}/archive", json={"archived": archived}).raise_for_status().json()


def test_restore_same_files_claims_history_and_calendar(owner, monkeypatch, tmp_path):
    c = owner
    monkeypatch.setattr(catalog, "storage", tmp_path)
    course, other = create(c), create(c)
    cid = course["id"]
    path = f"courses/{cid}"
    upload = send(c, cid, 1)
    fragments = process(c, upload)
    video = send(c, cid, 7)
    process(c, video)
    task = next(a for a in c.get(path + "/assignments").json() if a["title"] == "КТ-1")
    claim = task["claims"][0]
    c.post(
        f"claims/{claim['id']}/decisions", json={"version": task["version"], "action": "confirm"}
    ).raise_for_status()
    tid = c.post(path + "/questions", json={"question": "Что сдавать?"}).json()["conversation_id"]
    calendar = c.get("calendar").json()
    assert len(calendar) == 1 and calendar[0]["course_id"] == cid
    links = [
        path + "/calendar",
        path + "/assignments",
        path + "/sources",
        path + "/lessons",
        f"conversations/{tid}",
        f"assignments/{task['id']}/history",
        f"fragments/{fragments[0]['id']}/context",
        f"sources/{upload['source_id']}/content",
        f"jobs/{video['job_id']}",
        f"imports/{upload['batch_id']}",
    ]
    content = [c.get(link).raise_for_status().content for link in links]
    files = {f: f.read_bytes() for f in tmp_path.iterdir()}
    assert len(files) == 2
    archived = change(c, cid, True)
    assert archived == {**course, "archived": True}
    assert c.get("courses").json() == [other]
    assert c.get("courses?archived=true").json() == [archived]
    assert c.get("calendar").json() == [] and c.get("imports").json() == []
    assert files == {f: f.read_bytes() for f in tmp_path.iterdir()}
    assert c.post("courses", json=course).status_code == 409
    assert change(c, cid, False) == course
    assert c.get("courses").json() == [course, other]
    assert c.get("courses?archived=true").json() == []
    assert c.get("calendar").json() == calendar
    assert len(c.get("imports").json()) == 2
    assert content == [c.get(link).raise_for_status().content for link in links]


def test_owner_only_and_idempotent_archive(owner):
    c = owner
    cid = create(c)["id"]
    url = f"courses/{cid}/archive"
    data = {"archived": True}
    from lecturemind.seed import seed

    seed()
    guest = account("guest")
    assert guest.put(url, json=data).status_code == 404
    assert TestClient(app).put("/api/v1/" + url, json=data).status_code == 401
    assert c.put(url, json={"archived": "false"}).status_code == 422
    assert c.delete(f"courses/{cid}").status_code == 405
    with ThreadPoolExecutor(2) as pool:
        replies = list(pool.map(lambda _: change(c, cid, True), range(2)))
    assert replies[0] == replies[1]
    assert c.get("courses").json() == []
    assert c.get("courses?archived=true").json() == replies[:1]
    assert not any(row["id"] == cid for row in guest.get("courses?archived=true").json())
    assert guest.put(url, json={"archived": False}).status_code == 404
    assert change(c, cid, False) == change(c, cid, False)


def test_archive_keeps_running_and_queued_imports(owner):
    c = owner
    cid = create(c)["id"]
    running, queued = send(c, cid, 5), send(c, cid, 1)
    with engine.begin() as db:
        job = first(
            db,
            """UPDATE jobs SET token=:t,state='running',attempts=1,lease=now()+interval '30 seconds'
            WHERE id=:j AND state='queued' RETURNING *""",
            j=running["job_id"],
            t=uuid4().hex,
        )
    change(c, cid, True)
    assert c.get(f"jobs/{running['job_id']}").json()["state"] == "running"
    assert c.get(f"jobs/{queued['job_id']}").json()["state"] == "queued"
    worker.process(job)
    assert c.get(f"jobs/{running['job_id']}").json()["state"] == "succeeded"
    change(c, cid, False)
    assert process(c, queued)
    assert len(c.get(f"courses/{cid}/sources").json()) == 2


def test_archived_course_not_selected_by_inbox_rule(owner):
    c = owner
    cid = create(c)["id"]
    c.post("rules", json={"course_id": cid, "pattern": "матан"}).raise_for_status()
    file = {"name": "матан/лекция.txt", "size": 6}

    def preview():
        return c.post("imports/preview", json={"items": [file]}).json()[0]["course_id"]

    assert preview() == cid
    change(c, cid, True)
    assert preview() is None and not c.get("rules").json()
    change(c, cid, False)
    assert preview() == cid and len(c.get("rules").json()) == 1


def test_reimport_example_restores_its_original_batch(owner):
    c = owner
    path = "examples/algorithms/import"
    original = c.post(path).raise_for_status().json()
    change(c, original["course_id"], True)
    assert c.post(path).raise_for_status().json() == original
    assert c.get("courses").json()[0]["id"] == original["course_id"]
    assert c.get("courses?archived=true").json() == []
    assert len(c.get("imports").json()) == 1
