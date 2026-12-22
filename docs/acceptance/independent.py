"""Дополнительные проверки по HTTP. Только новый синтетический курс в локальном демо."""

import io
import os
import time
from pathlib import Path
from uuid import uuid4
from zipfile import ZipFile, ZipInfo

import httpx
from pypdf import PdfWriter

assert __debug__
root = "http://127.0.0.1:" + str(int(os.getenv("LM_PORT", "8080")))
version = httpx.get(root + "/health/ready", trust_env=False).raise_for_status().json()
assert version["demo"] and version["ok"]
print(version)
files = sorted(Path("tests/fixtures/samples").glob("*"))
batch = Path("tests/fixtures/batch")


def session(login):
    c = httpx.Client(base_url=root + "/api/v1/", timeout=90, trust_env=False)
    c.post("sessions", json={"login": login, "password": login + "-demo"}).raise_for_status()
    return c


c = session("student")
guest = session("guest")


def course():
    data = (
        c.post("courses", json={"name": "ПСИ " + uuid4().hex[:6], "semester": "2026"})
        .raise_for_status()
        .json()
    )
    return "courses/" + str(data["id"])


def get(url):
    return c.get(url).raise_for_status().json()


def put(course, path):
    return (
        c.post(course + "/sources", files={"file": (path.name, path.read_bytes())})
        .raise_for_status()
        .json()
    )


def wait(record, state="succeeded"):
    for _ in range(600):
        job = get("jobs/" + str(record["job_id"]))
        if job["state"] in ("failed", "succeeded", "cancelled"):
            assert job["state"] == state, job
            return job
        time.sleep(0.5)
    raise TimeoutError()


def zipbytes(names):
    buf = io.BytesIO()
    with ZipFile(buf, "w") as z:
        for name in names:
            z.writestr(name, b"test")
    return buf.getvalue()


def mixed():
    u = course()
    malicious = zipbytes(["../x.txt"])
    data = [("bad.zip", malicious), (files[4].name, files[4].read_bytes())]
    b = (
        c.post(
            "imports",
            json={
                "course_id": int(u.split("/")[1]),
                "items": [{"name": n, "size": len(f)} for n, f in data],
            },
        )
        .raise_for_status()
        .json()
    )
    url = "imports/" + str(b["id"])
    codes = [
        c.put(url + "/items/" + str(item["id"]), files={"file": file}).status_code
        for item, file in zip(b["items"], data, strict=True)
    ]
    assert codes == [422, 202], codes
    pdf = c.post(url + "/complete").raise_for_status().json()["items"][1]
    wait(pdf)
    symlink = ZipInfo("link.txt")
    symlink.external_attr = 0o120777 << 16
    for names in [["test.zip"], [symlink], [f"{i}.txt" for i in range(1001)]]:
        codes.append(
            c.post(u + "/sources", files={"file": ("test.zip", zipbytes(names))}).status_code
        )
    codes.append(
        c.post(u + "/sources", files={"file": ("big.txt", b"a" * (8 * 1024**2 + 1))}).status_code
    )
    assert codes[2:] == [422, 422, 422, 413], codes
    errors = []
    for encrypted in (False, True):
        w = PdfWriter()
        w.add_blank_page(80, 100)
        if encrypted:
            w.encrypt(uuid4().hex)
        buf = io.BytesIO()
        w.write(buf)
        row = (
            c.post(u + "/sources", files={"file": ("blank.pdf", buf.getvalue())})
            .raise_for_status()
            .json()
        )
        errors.append(wait(row, "failed")["error"])
    assert len(set(errors)) == 2
    assert c.post(u + "/sources", files={"file": ("bad.mp4", b"bad")}).status_code == 415
    print("AT-009", codes, errors, "MP4 415")
    ask = {"question": "Как называется учебный стенд?"}
    answer = c.post(u + "/questions", json=ask).raise_for_status().json()
    assert "Зелёный маяк" in answer["answer"]
    fid = answer["claims"][0]["citations"][0]["fragment_id"]
    src = "sources/" + str(pdf["source_id"])
    c.delete(src).raise_for_status()
    for path in [src + "/content", f"fragments/{fid}/context"]:
        assert c.get(path).status_code == 404
    assert not get("conversations/" + str(answer["conversation_id"]))
    for endpoint in ["/search", "/questions"]:
        assert not c.post(u + endpoint, json=ask).raise_for_status().json()["claims"]
    print("AT-016 PDF 404, история и оба запроса без цитат")
    v = put(u, files[5])
    wait(v)
    src = "sources/" + str(v["source_id"])
    headers = {"Range": "bytes=0-99"}
    resp = c.get(src + "/content", headers=headers)
    assert resp.status_code == 206 and len(resp.content) == 100
    assert guest.get(src + "/content", headers=headers).status_code == 404
    assert guest.delete(src).status_code == 404
    assert c.get(src + "/content", headers=headers).content == resp.content
    print(
        "AT-006 Range 206, 100 байт, чужой GET и DELETE 404, байты совпали",
        resp.headers.get("cache-control"),
    )
    chat = put(u, files[3])
    wait(chat)
    tasks = get(u + "/assignments")
    observed = [(a["title"], r["value"]) for a in tasks for r in a["claims"]]
    print("AT-007 HTML", observed)
    assert any(v == "2026-11-21" for _, v in observed)


def semester():
    u = course()
    z = batch / "A_same_files.zip"
    rec = put(u, z)
    a = [i for i in get("imports/" + str(rec["batch_id"]))["items"] if i["source_id"]]
    assert len(a) == 13 and len(get(u + "/lessons")) == 13
    before = {r["job_id"]: wait(r)["attempts"] for r in a}
    for r in get(u + "/sources"):
        if r["status"] == "NO_SPEECH":
            p = "sources/" + str(r["id"]) + "/content"
            resp = c.get(p, headers={"Range": "bytes=0-99"})
            assert resp.status_code == 206 and len(resp.content) == 100
            assert guest.get(p).status_code == 404
            print("AT-018", r["name"], "NO_SPEECH, Range 206")
    rec = put(u, z)
    again = [i for i in get("imports/" + str(rec["batch_id"]))["items"] if i["source_id"]]
    assert len(again) == 13 and all(i["state"] == "duplicate" for i in again)
    copy = put(u, batch / "B/Другая копия.mp4")
    assert copy["state"] == "duplicate" and copy["job_id"] in before
    assert {r["job_id"]: wait(r)["attempts"] for r in again} == before
    assert len(get(u + "/lessons")) == 13
    print("AT-019 ZIP 13, повтор 13 + 1 дублей, попытки прежние", before)
    lessons = get(u + "/lessons")
    ids = [r["id"] for r in lessons if r["day"] in ("2026-10-13", "2026-12-01")]
    res = (
        c.post(
            u + "/questions",
            json={
                "lesson_ids": ids,
                "question": "What should I show and include for the project review?",
            },
        )
        .raise_for_status()
        .json()
    )
    print("AT-022 EN", res["answer"])
    assert "search" in res["answer"].lower() and "repository" in res["answer"].lower()
    for f in (batch / "B").glob("*"):
        wait(put(u, f))
    lessons = get(u + "/lessons")
    assert len(lessons) == 15 and sum(1 for r in lessons if r["day"]) == 14
    undated = next(r for r in lessons if r["day"] is None)
    sources = get(u + "/sources")
    common = [r["name"] for r in sources if not r["lesson_ids"]]
    assert common == ["Материалы к проекту.txt"], common
    row = next(r for r in sources if r["id"] in undated["source_ids"])
    attempts = wait(row)["attempts"]
    lid = undated["id"]
    c.patch(
        "lessons/" + str(lid), json={"day": "2026-09-01", "title": "Семинар", "topic": "Введение"}
    ).raise_for_status()
    assert get(u + "/lessons")[0]["id"] == lid
    current = next(r for r in get(u + "/sources") if r["id"] == row["id"])
    assert current["job_id"] == row["job_id"] and wait(current)["attempts"] == attempts
    print("AT-020", common, "семинар стал первым, новых попыток 0")
    c.delete("sessions/current").raise_for_status()
    guest.delete("sessions/current").raise_for_status()


if __name__ == "__main__":
    mixed()
    semester()
    print("PASS")
