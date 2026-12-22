from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
from uuid import uuid4
from zipfile import ZipFile

import httpx
import pytest
from argon2 import PasswordHasher
from fastapi.testclient import TestClient
from test_core import account

from lecturemind import examples, imports, worker
from lecturemind.api import app
from lecturemind.db import engine, first, rows
from scripts import demo_ru


@pytest.fixture()
def owner(monkeypatch, tmp_path):
    """Личные копии не должны затрагивать предметы локального демо-профиля."""
    monkeypatch.setattr(imports, "storage", tmp_path)
    monkeypatch.setattr(worker, "storage", tmp_path)
    login = uuid4().hex
    with engine.begin() as db:
        uid = first(
            db,
            "INSERT INTO users(login,password_hash) VALUES(:l,:p) RETURNING id",
            l=login,
            p=PasswordHasher().hash(login + "-demo"),
        )["id"]
    try:
        yield account(login)
    finally:
        with engine.begin() as db:
            rows(db, "DELETE FROM courses WHERE owner=:u", u=uid)
            rows(db, "DELETE FROM sessions WHERE owner=:u", u=uid)
            rows(db, "DELETE FROM users WHERE id=:u", u=uid)


def test_examples_require_demo_and_session(owner, monkeypatch):
    anon = TestClient(app, base_url="http://testserver/api/v1/")
    monkeypatch.setattr(examples, "demo", False)
    for method, path in (
        ("GET", "examples"),
        ("GET", "examples/algorithms/download"),
        ("GET", "examples/algorithms/update"),
        ("POST", "examples/algorithms/import"),
    ):
        assert anon.request(method, path).status_code == 401
        assert owner.request(method, path).status_code == 404


def test_bundles(owner, monkeypatch, tmp_path):
    catalog = owner.get("examples").json()
    assert [e["name"] for e in catalog] == ["Алгоритмы", "Базы данных", "Дизайн интерфейсов"]
    for entry in catalog:
        url = "examples/" + entry["slug"]
        response = owner.get(url + "/download")
        assert response.headers["content-type"] == "application/zip"
        assert "attachment" in response.headers["content-disposition"]
        with ZipFile(BytesIO(response.content)) as bundle:
            assert bundle.namelist() == entry["files"]
            assert sorted(name.split(".")[-1] for name in bundle.namelist()) == [
                "mp4",
                "mp4",
                "pdf",
                "txt",
                "zip",
            ]
            for name in bundle.namelist():
                assert bundle.read(name) == examples._path(entry["name"], name).read_bytes()
        update = owner.get(url + "/update")
        if entry["slug"] == "algorithms":
            assert update.content == examples._path("Перенос", entry["update"]).read_bytes()
        else:
            assert entry["update"] is None and update.status_code == 404
    assert owner.get("examples/unknown/download").status_code == 404
    assert owner.post("examples/unknown/import").status_code == 404
    monkeypatch.setattr(examples, "ROOT", tmp_path)
    assert owner.get("examples/design/download").status_code == 503


def _process_chat(job_id):
    # Берём ровно одно задание. Очереди других профилей и модели ASR тесту не нужны.
    with engine.begin() as db:
        job = first(
            db,
            """UPDATE jobs SET token=:t, state='running', attempts=1,
                      lease=now()+interval '30 seconds'
               WHERE id=:j AND state='queued' RETURNING *""",
            j=job_id,
            t=uuid4().hex,
        )
    worker.process(job)


def test_imports_extract_pending_deadlines(owner):
    dates = {
        "algorithms": "2026-12-24T18:00",
        "databases": "2026-12-25T17:00",
        "design": "2026-12-24T16:00",
    }
    for entry in owner.get("examples").json():
        slug = entry["slug"]
        response = owner.post(f"examples/{slug}/import")
        assert response.status_code == 202, response.text
        ids = response.json()
        url = f"courses/{ids['course_id']}"
        course = owner.get(url).json()
        assert course["name"] == entry["name"] and course["semester"] == "Зима 2026/27"
        assert course["trusted"] == [
            {
                "course_id": ids["course_id"],
                "chat_id": entry["chat_id"],
                "author_id": entry["author_id"],
            }
        ]
        batch = owner.get(f"imports/{ids['batch_id']}").json()
        assert batch["completed"] and len(batch["items"]) == 5
        assert all(i["state"] == "accepted" and i["job_id"] for i in batch["items"])
        sources = owner.get(url + "/sources").json()
        assert len(sources) == 5 and all(s["language"] == "ru" for s in sources)
        chat = next(s for s in sources if s["kind"] == "telegram")
        _process_chat(chat["job_id"])
        tasks = owner.get(url + "/assignments").json()
        assert all(task["deadline"] is None for task in tasks)
        claims = {
            task["title"]: claim
            for task in tasks
            for claim in task["claims"]
            if claim["attribute"] == "deadline" and claim["value"]
        }
        assert len(claims) == 4 and claims["КТ-1"]["value"] == dates[slug]
        assert all(claim["state"] == "pending" for claim in claims.values())
        assert claims["КТ-1"]["evidence"][0]["trusted"]
        assert set(demo_ru.verified_claims(slug, chat["id"], tasks)) == {
            claim["id"] for claim in claims.values()
        }
        with pytest.raises(ValueError):
            demo_ru.verified_claims(slug, -1, tasks)
        claims["КТ-1"]["evidence"][0]["trusted"] = False
        with pytest.raises(ValueError):
            demo_ru.verified_claims(slug, chat["id"], tasks)
        assert all(row["course_id"] != course["id"] for row in owner.get("calendar").json())
        claim_id = claims["КТ-1"]["id"]
        assert (
            owner.post(
                f"claims/{claim_id}/decisions", json={"version": 1, "action": "confirm"}
            ).status_code
            == 200
        )
    assert len(owner.get("courses").json()) == 3
    events = owner.get("calendar").json()
    assert len(events) == 3 and [e["deadline"] for e in events] == sorted(dates.values())
    assert {e["course_name"] for e in events} == {"Алгоритмы", "Базы данных", "Дизайн интерфейсов"}
    assert all(e["title"] == "КТ-1" and e["claims"] == [] for e in events)
    from lecturemind.seed import seed

    seed()
    foreign = account("guest").get("calendar").json()
    assert {e["id"] for e in events}.isdisjoint(e["id"] for e in foreign)


def test_concurrent_import_preserves_other_courses_and_settings(owner):
    info = {"name": "Алгоритмы", "semester": "Зима 2026/27"}
    personal = owner.post("courses", json=info).json()
    route = "examples/algorithms/import"
    second = account(owner.get("me").json()["login"])
    with ThreadPoolExecutor(max_workers=2) as pool:
        responses = list(pool.map(lambda client: client.post(route), (owner, second)))
    assert all(r.status_code == 202 for r in responses)
    assert sum(r.headers.get("X-LectureMind-Created") == "1" for r in responses) == 1
    ids = responses[0].json()
    assert ids == responses[1].json() and ids["course_id"] != personal["id"]
    assert owner.get(f"courses/{personal['id']}").json()["trusted"] == []
    assert owner.get(f"courses/{personal['id']}/sources").json() == []
    assert len(owner.get("courses").json()) == 2 and len(owner.get("imports").json()) == 1
    url = f"courses/{ids['course_id']}"
    assert owner.get(url).json()["name"] == "Алгоритмы (пример)"
    choice = {"chat_id": "8101", "author_id": "user999"}
    assert owner.put(url + "/trusted-authors", json=choice).status_code == 200
    assert owner.post(route).json() == ids
    assert owner.get(url).json()["trusted"] == [{"course_id": ids["course_id"], **choice}]


def test_import_failure_removes_files_and_database_rows(owner, monkeypatch, tmp_path):
    # После успешного переноса ZIP в хранилище срабатывает лимит следующего файла.
    monkeypatch.setitem(imports.LIMITS, "pdf", 0)
    assert owner.post("examples/design/import").status_code == 413
    assert owner.get("courses").json() == owner.get("imports").json() == []
    assert list(tmp_path.iterdir()) == []


def test_demo_url_must_be_local():
    assert demo_ru.local_url("http://127.0.0.1:8080").host == "127.0.0.1"
    assert demo_ru.local_url("http://localhost:9000/").port == 9000
    for base in (
        "https://example.org",
        "http://localhost.example.org",
        "https://localhost@example.org",
        "https://user@localhost",
        "http://127.0.0.1:8080/path",
        "ftp://localhost",
    ):
        with pytest.raises(ValueError):
            demo_ru.local_url(base)


@pytest.mark.parametrize(("show_calendar", "created"), [(False, True), (True, False)])
def test_demo_never_confirms_without_both_flags(show_calendar, created):
    imported = []

    def endpoint(request):
        path = request.url.path
        if path == "/health/ready":
            return httpx.Response(200, json={"ok": True, "demo": True})
        if path in {"/api/v1/sessions", "/api/v1/me"}:
            return httpx.Response(200, json={"login": "student", "id": 42, "demo": True})
        if path.startswith("/api/v1/examples/") and path.endswith("/import"):
            imported.append(path.split("/")[-2])
            return httpx.Response(
                202,
                json={"course_id": len(imported), "batch_id": len(imported)},
                headers={"X-LectureMind-Created": "1"} if created else {},
            )
        if path.startswith("/api/v1/courses/") and request.method == "GET":
            return httpx.Response(200, json={"owner": 42, "name": imported[-1]})
        pytest.fail(f"Лишний запрос {request.method} {path}")

    with httpx.Client(base_url="http://localhost", transport=httpx.MockTransport(endpoint)) as c:
        demo_ru.run(c, show_calendar)
    assert imported == ["algorithms", "databases", "design"]
