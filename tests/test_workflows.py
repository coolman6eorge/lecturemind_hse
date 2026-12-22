import os
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from test_core import account, fixtures, process, send

from lecturemind import retrieval, worker
from lecturemind.api import app
from lecturemind.db import engine, rows


def new(c):
    return c.post("courses", json={"name": uuid4().hex, "semester": "Осень"}).json()["id"]


@pytest.fixture
def pack():
    from lecturemind.seed import seed

    seed()
    c = account()
    cid = new(c)
    return c, cid, f"courses/{cid}"


def trust(c, url):
    assert (
        c.put(url + "/trusted-authors", json={"chat_id": "7001", "author_id": "user1"}).status_code
        == 200
    )


def test_versions(pack):
    c, cid, url = pack
    trust(c, url)

    def task():
        return next(a for a in c.get(url + "/assignments").json() if a["title"] == "КТ-4")

    for n, day in enumerate(("15", "18", "19"), 1):
        fs = process(c, send(c, cid, n))
        if n > 1:
            assert fs[-1]["locator"]["revision"] == n - 1
        a = task()
        assert a["version"] == n
        claim = a["claims"][-1]
        assert claim["value"] == "2026-12-" + day
        if n > 1:
            assert c.get(url + "/calendar").json()[0]["deadline"] == a["deadline"]
            assert c.get(url + "/conflicts").json()
        payload = {"version": n, "action": "confirm"}
        endpoint = f"claims/{claim['id']}/decisions"
        with ThreadPoolExecutor(2) as pool:
            codes = list(pool.map(lambda _: c.post(endpoint, json=payload).status_code, range(2)))
        assert sorted(codes) == [200, 409]
        assert c.get(url + "/calendar").json()[0]["deadline"] == claim["value"]
    assert send(c, cid, 2)["state"] == "duplicate"
    entry = f"assignments/{task()['id']}"
    history = c.get(entry + "/history").json()
    assert [r["details"]["value"][-2:] for r in history] == ["15", "18", "19"]
    assert c.patch(entry, json={"progress": "submitted"}).json()["progress"] == "submitted"
    assert c.get(entry).json()["deadline"] == "2026-12-19"
    assert account("guest").get(entry + "/history").status_code == 404


def test_correction(pack):
    c, cid, url = pack
    process(c, send(c, cid, 1))
    a = c.get(url + "/assignments").json()
    due = next(r for r in a if r["title"] == "КТ-1")["claims"][0]
    endpoint = f"claims/{due['id']}/decisions"
    data = {"version": 1, "action": "correct", "value": "2026-12-13"}
    assert c.post(endpoint, json=data).status_code == 422
    assert (
        c.post(endpoint, json={**data, "reason": "Проверил источник"}).json()["deadline"]
        == data["value"]
    )
    assert c.get(url + "/calendar?start=2027-01-01").json() == []


def test_authority_and_erase(pack):
    c, cid, url = pack
    upload = send(c, cid, 1)
    fragments = process(c, upload)
    trust(c, url)
    q = {"question": "До какого числа сдавать видео?"}
    answer = c.post(url + "/questions", json=q).json()
    assert answer["status"] == "insufficient_evidence"
    assert "Точный срок видео" in answer["answer"]
    assert {cl["citations"][0]["locator"]["message_id"] for cl in answer["claims"]} == {104}
    tid = answer["conversation_id"]
    assert c.get(url + "/conversations").json()[0]["id"] == tid
    other = account("guest")
    sid = upload["source_id"]
    file = f"sources/{sid}"
    context = f"fragments/{fragments[3]['id']}/context"
    for path in [
        url,
        url + "/assignments",
        url + "/lessons",
        url + "/conversations",
        file + "/content",
        file + "/fragments",
        context,
        f"conversations/{tid}",
        f"imports/{upload['batch_id']}",
        f"jobs/{upload['job_id']}",
    ]:
        assert other.get(path, headers={"Range": "bytes=0-9"}).status_code == 404, path
        assert TestClient(app).get("/api/v1/" + path).status_code == 401
    assert other.post(url + "/questions", json=q).status_code == 404
    assert (
        c.post(f"courses/{new(c)}/questions", json={**q, "conversation_id": tid}).status_code == 404
    )
    assert c.delete(file).status_code == 200
    assert c.get(context).status_code == 404
    assert c.get(file + "/content").status_code == 404
    assert not c.get(f"conversations/{tid}").json()
    assert not c.post(url + "/questions", json=q).json()["claims"]
    assert not c.get(url + "/assignments").json()


def test_documents(pack, monkeypatch):
    c, cid, url = pack
    html = process(c, send(c, cid, 4))
    assert [r["locator"]["message_id"] for r in html] == [501, 502, 503, 504]
    assert html[1]["locator"]["author"] == "Ведущий"
    pdf = send(c, cid, 5)
    process(c, pdf)
    assert (
        c.get(f"sources/{pdf['source_id']}/content", headers={"Range": "bytes=0-3"}).content
        == b"%PDF"
    )
    for query, page in [("Как называется учебный стенд?", 2), ("Покажите сквозной сценарий", 1)]:
        res = c.post(url + "/questions", json={"question": query}).json()
        assert res["status"] == "degraded", res
        assert res["claims"][0]["citations"][0]["locator"]["page"] == page
        if page == 2:
            assert "Зелёный маяк" in res["answer"]
    q = {"question": "учебный стенд"}
    monkeypatch.setattr(retrieval, "ai_on", True)
    monkeypatch.setattr(retrieval.ai, "embed", lambda _: [[0.1] * 384])
    monkeypatch.setattr(retrieval.ai, "generate", lambda *_: ["unknown"])
    assert c.post(url + "/questions", json=q).json()["status"] == "degraded"

    def unavailable(*args):
        raise RuntimeError("offline")

    monkeypatch.setattr(retrieval.ai, "embed", unavailable)
    assert c.post(url + "/questions", json=q).json()["status"] == "degraded"


def batch(c, cid, paths):
    data = {"course_id": cid, "items": [{"name": p.name, "size": p.stat().st_size} for p in paths]}
    assert len(c.post("imports/preview", json=data).json()) == len(paths)
    b = c.post("imports", json=data).json()
    for item, f in zip(b["items"], paths, strict=True):
        assert (
            c.put(
                f"imports/{b['id']}/items/{item['id']}", files={"file": (f.name, f.read_bytes())}
            ).status_code
            == 202
        )
    return c.get(f"imports/{b['id']}").json()["items"]


def test_semester(pack):
    c, cid, url = pack
    a = list((fixtures / "batch/A").glob("*.mp4"))
    b = list((fixtures / "batch/B").glob("*"))
    z = fixtures / "batch/A_same_files.zip"
    batch(c, cid, a[::-1])
    assert len(c.get(url + "/lessons").json()) == 13
    items = batch(c, cid, [z])
    assert len([r for r in items if r["state"] == "duplicate"]) == 13
    assert len([r for r in batch(c, cid, b) if r["state"] == "duplicate"]) == 1
    other = new(c)
    batch(c, other, b[::-1])
    batch(c, other, [z])

    def layout(course):
        return [
            (lesson["day"], lesson["clock"], len(lesson["source_ids"]))
            for lesson in c.get(f"courses/{course}/lessons").json()
        ]

    assert len(layout(cid)) == 15
    assert layout(cid) == layout(other)
    assert [r[1:] for r in layout(cid) if r[0] == "2026-12-01"] == [
        ("15:00:00", 1),
        ("19:39:03", 2),
    ]
    lesson = c.get(url + "/lessons").json()[-1]
    lid = lesson["id"]
    assert (
        c.patch(
            f"lessons/{lid}", json={"day": "2026-09-01", "title": "Семинар", "topic": "Введение"}
        ).status_code
        == 200
    )
    assert c.get(f"lessons/{lid}").json()["topic"] == "Введение"
    sid = lesson["source_ids"][0]
    assert c.put(f"sources/{sid}/links", json={"lesson_ids": [lid]}).status_code == 200
    assert (
        c.post(
            f"courses/{other}/questions", json={"question": "текст", "lesson_ids": [lid]}
        ).status_code
        == 404
    )
    assert c.put(f"sources/{sid}/links", json={"lesson_ids": []}).status_code == 200
    with engine.begin() as db:
        for i in [cid, other]:
            rows(db, "DELETE FROM courses WHERE id=:i", i=i)


def test_rules_and_partial(pack):
    c, cid, url = pack
    second = new(c)
    for name, i in [("Архитектура", cid), ("Математика", second)]:
        assert c.post("rules", json={"course_id": i, "pattern": name}).status_code == 200
    opts = [
        {"name": f"{n}/1.txt", "size": 8}
        for n in ["Архитектура", "Математика", "Архитектура/Математика"]
    ]
    b = c.post("imports", json={"items": opts}).json()
    assert [r["course_id"] for r in b["items"]] == [cid, second, None]
    for item in b["items"]:
        path = f"imports/{b['id']}/items/{item['id']}"
        assert c.put(path, files={"file": ("1.txt", b"1234")}).status_code == 422
        assert c.put(path, files={"file": ("1.txt", b"12345678")}).status_code == 202
    assert c.get("imports").json()[0]["items"][2]["state"] == "review"
    assert c.post(path + "/assign", json={"course_id": cid}).json()["state"] == "duplicate"
    for r in c.get("rules").json():
        assert c.delete(f"rules/{r['id']}").status_code == 200


def test_worker(pack):
    c, cid, url = pack
    upload = send(c, cid, 7)
    jid = upload["job_id"]
    path = f"jobs/{jid}"
    assert c.post(path + "/cancel").json()["state"] == "cancelled"
    assert c.post(path + "/retry").json()["state"] == "queued"
    while (old := worker.claim()) and old["id"] != jid:
        worker.process(old)
    assert old
    with engine.begin() as db:
        rows(db, "UPDATE jobs SET lease=now()-interval '1 minute' WHERE id=:j", j=jid)
    winner = worker.claim()
    assert winner["id"] == old["id"] and winner["token"] != old["token"]
    worker.process(old)
    assert c.get(path).json()["state"] == "running"
    worker.process(winner)
    assert c.get(url + "/sources").json()[0]["status"] == "NO_SPEECH"
    assert c.get(path).json()["attempts"] == 2
    assert c.post(path + "/retry").status_code == 409


def test_identity_and_limits(pack, monkeypatch):
    c, cid, url = pack
    assert c.get("me").json()["login"] == "student"
    assert c.get("courses").status_code == 200
    assert c.get(url).json()["timezone"] == "Europe/Moscow"
    assert c.get("../bad").status_code == 404
    rec = send(c, cid, 1, headers={"Idempotency-Key": "one"})
    assert send(c, cid, 1, headers={"Idempotency-Key": "one"})["source_id"] == rec["source_id"]
    assert (
        c.post(
            url + "/sources",
            files={"file": ("x.txt", b"other")},
            headers={"Idempotency-Key": "one"},
        ).status_code
        == 409
    )
    assert c.post(url + "/sources", files={"file": ("x.exe", b"abc")}).status_code == 415
    monkeypatch.setenv("LM_QUEUE", "0")
    assert c.post(url + "/sources", files={"file": ("x.txt", b"text")}).status_code == 429
    assert c.delete("sessions/current").status_code == 200
    assert c.get("me").status_code == 401
    assert c.post("sessions", json={"login": "student", "password": "unknown"}).status_code == 401
    with TestClient(app) as anon:
        assert anon.get("/health/live").json()["ok"]
        assert anon.get("/health/ready").json()["ok"]
        assert anon.get("/metrics").status_code == 403
        monkeypatch.setenv("LM_METRICS_TOKEN", uuid4().hex)
        assert (
            "lm_requests_total"
            in anon.get(
                "/metrics", headers={"Authorization": "Bearer " + os.environ["LM_METRICS_TOKEN"]}
            ).text
        )


def test_exact_terms_survive_higher_vector_score(pack, monkeypatch):
    """Более похожий по смыслу текст с одним общим словом не вытесняет точное сочетание."""
    c, cid, url = pack
    for i, body in enumerate(
        ["A practical experiment in class", "The practical exercise is about charts"]
    ):
        out = c.post(url + "/sources", files={"file": (f"lesson{i}.txt", body.encode())}).json()
        process(c, out)
    with engine.begin() as db:
        for i in [0, 1]:
            vector = [float(i), float(1 - i)] + [0.0] * 382
            rows(
                db,
                "UPDATE fragments f SET embedding=CAST(:v AS vector),model=:m FROM sources s WHERE f.source_id=s.id AND s.course_id=:c AND s.name=:n",
                c=cid,
                n=f"lesson{i}.txt",
                v=str(vector),
                m=retrieval.ai.EMBED_MODEL,
            )
    monkeypatch.setattr(retrieval, "ai_on", True)
    monkeypatch.setattr(retrieval.ai, "embed", lambda _: [[0.0, 1.0] + [0.0] * 382])
    answer = c.post(url + "/search", json={"question": "What is the practical exercise?"}).json()
    assert "charts" in answer["claims"][0]["text"]


def test_parallel_and_rights(pack):
    c, cid, url = pack
    clients = [account(), account()]
    with ThreadPoolExecutor(2) as pool:
        results = list(pool.map(lambda client: send(client, cid, 1), clients))
    assert {r["state"] for r in results} == {"accepted", "duplicate"}
    assert len({r["job_id"] for r in results}) == 1
    assert len(process(c, results[0])) == 7
    guest = account("guest")
    other = new(guest)
    own_copy = send(guest, other, 1)
    assert own_copy["state"] == "accepted"
    assert own_copy["source_id"] != results[0]["source_id"]
    assert c.get(f"courses/{other}").status_code == 404
    assert c.post(f"courses/{other}/search", json={"question": "КТ-4"}).status_code == 404
    assert not c.post(f"courses/{new(c)}/search", json={"question": "КТ-4"}).json()["claims"]
    for path in ["content", "fragments"]:
        assert guest.get(f"sources/{results[0]['source_id']}/{path}").status_code == 404


def test_two_workers_delete_and_fix(pack):
    c, cid, url = pack
    while worker.tick():
        pass
    a = send(c, cid, 1)
    b = send(c, cid, 5)
    with ThreadPoolExecutor(2) as pool:
        jobs = list(pool.map(lambda _: worker.claim(), range(2)))
    assert {j["id"] for j in jobs} == {a["job_id"], b["job_id"]}
    assert c.delete("sources/" + str(a["source_id"])).status_code == 200
    for j in jobs:
        worker.process(j)
    assert c.get("jobs/" + str(a["job_id"])).status_code == 404
    assert c.get("jobs/" + str(b["job_id"])).json()["state"] == "succeeded"
    assert not c.post(url + "/search", json={"question": "ведомость"}).json()["claims"]
    dst = new(c)
    move = f"sources/{b['source_id']}/links"
    assert (
        c.put(move, json={"lesson_ids": [], "course_id": new(account("guest"))}).status_code == 404
    )
    assert c.put(move, json={"lesson_ids": [], "course_id": dst}).status_code == 200
    assert worker.tick()
    assert "Зелёный" in c.post(f"courses/{dst}/search", json={"question": "стенд"}).json()["answer"]
    assert "Зелёный" not in c.post(url + "/search", json={"question": "стенд"}).json()["answer"]


def test_delivery_requirements_and_date_are_distinct(pack):
    c, cid, url = pack

    def ask(text, **extra):
        return (
            c.post(url + "/questions", json={"question": text, **extra}).raise_for_status().json()
        )

    process(c, send(c, cid, 1))
    assert ask("Как отправить видео защиты?")["status"] == "insufficient_evidence"
    trust(c, url)
    for q in ["Куда сдавать видео?", "Как отправить видео защиты?"]:
        answer = ask(q)
        assert answer["status"] == "answered"
        assert "личные сообщения" in answer["answer"]
        assert answer["claims"][0]["citations"][0]["locator"]["message_id"] == 104
    assert ask("Что нужно для КТ-4?")["status"] == "insufficient_evidence"
    assert ask("Куда прислать видео?", lesson_ids=[])["claims"] == []
    assert ask("Какие требования к КТ-2?")["claims"] == []
    process(c, send(c, cid, 5))
    answer = ask("Что требуется для КТ-4?")
    assert "протокол испытаний" in answer["answer"] and "15.12" not in answer["answer"]
    assert answer["claims"][0]["citations"][0]["locator"]["page"] == 2
    assert ask("Когда нужно отправить видео?")["status"] == "insufficient_evidence"
