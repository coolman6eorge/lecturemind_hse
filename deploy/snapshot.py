"""AT-015. Остановить писателей, сделать согласованную копию и проверить на новом томе."""

from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import sys
import time
from contextlib import closing
from pathlib import Path
from uuid import uuid4

import httpx
import stage

HOME = Path(".local/backups")
PORT = 58084
RECOVERY = 58085
SAMPLES = Path("tests/fixtures/samples")
TABLES = (
    "users",
    "sessions",
    "courses",
    "trusted_authors",
    "rules",
    "lessons",
    "sources",
    "lesson_sources",
    "batches",
    "items",
    "jobs",
    "steps",
    "uploads",
    "fragments",
    "revisions",
    "origins",
    "assignments",
    "claims",
    "evidence",
    "decisions",
    "conversations",
    "turns",
)
DB = ("exec", "-T", "db")
UTIL = ("run", "--rm", "-T", "--no-deps", "api")
CHECK_FILES = """import hashlib,json,pathlib
def checksum(p):
    with p.open('rb') as src:
        return hashlib.file_digest(src,'sha256').hexdigest()
print(json.dumps({p.name:checksum(p) for p in pathlib.Path('/data').iterdir() if p.is_file()}))
"""
UNPACK = """import pathlib,sys,tarfile,shutil,re
root=pathlib.Path('/data')
if any(root.iterdir()):
    raise ValueError('Ожидался пустой том файлов')
with tarfile.open(fileobj=sys.stdin.buffer,mode='r|*') as tar:
    for m in tar:
        if m.isdir() and m.name in ('.','./'):
            continue
        name=m.name.removeprefix('./')
        if not m.isfile() or not re.fullmatch(r'(?:[0-9a-f]{32}|inbox-[0-9]+)',name):
            raise ValueError('Неверный внутренний ключ')
        with tar.extractfile(m) as src,(root/name).open('xb') as out:
            shutil.copyfileobj(src,out)
"""


def login(port: int, record: stage.Record) -> httpx.Client:
    client = httpx.Client(base_url=f"http://127.0.0.1:{port}", timeout=10, trust_env=False)
    health = client.get("/health/ready").raise_for_status().json()
    stage.ensure(
        health["version"] == record["sha"] and health["demo"], "Чужая версия или не тестовая среда"
    )
    client.post(
        "/api/v1/sessions", json={"login": "student", "password": "student-demo"}
    ).raise_for_status()
    return client


def seed(record: stage.Record) -> stage.Record:
    with closing(login(PORT, record)) as client:
        course = (
            client.post(
                "/api/v1/courses", json={"name": "Копия " + uuid4().hex[:8], "semester": "2026"}
            )
            .raise_for_status()
            .json()
        )
        refs = {"course": course["id"]}
        for kind, name in [("chat", "01_telegram_json.zip"), ("video", "07_silence.mp4")]:
            payload = (SAMPLES / name).read_bytes()
            info = (
                client.post(
                    f"/api/v1/courses/{course['id']}/sources", files={"file": (name, payload)}
                )
                .raise_for_status()
                .json()
            )
            refs[kind] = info["source_id"]
            for _ in range(120):
                job = client.get(info["url"]).raise_for_status().json()
                if job["state"] in ("failed", "succeeded"):
                    break
                time.sleep(0.25)
            stage.ensure(job["state"] == "succeeded", f"Не завершена обработка {name}")
        verify(client, refs)
        return refs


def verify(client: httpx.Client, refs: stage.Record) -> None:
    assignments = (
        client.get(f"/api/v1/courses/{refs['course']}/assignments").raise_for_status().json()
    )
    evidence = next(a for a in assignments if a["title"] == "КТ-4")["claims"][0]["evidence"][0]
    context = (
        client.get(f"/api/v1/fragments/{evidence['fragment_id']}/context").raise_for_status().json()
    )
    stage.ensure(
        context["source_id"] == refs["chat"]
        and context["locator"]["message_id"] == 101
        and "15.12.2026" in context["text"],
        "Утеряна цитата",
    )
    url = f"/api/v1/sources/{refs['video']}/content"
    first = client.get(url, headers={"Range": "bytes=0-63"}).raise_for_status()
    movie = client.get(url).raise_for_status().content
    stage.ensure(
        first.status_code == 206
        and first.content == movie[:64]
        and movie == (SAMPLES / "07_silence.mp4").read_bytes(),
        "Не совпадает диапазон медиа",
    )
    subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-xerror",
            "-i",
            "pipe:0",
            "-map",
            "0:v",
            "-map",
            "0:a",
            "-f",
            "null",
            "-",
        ],
        input=movie,
        timeout=25,
        check=True,
    )


def inspect_data(record: stage.Record, project: str, port: int) -> stage.Record:
    def sql(statement: str) -> str:
        return stage.dc(
            record,
            project,
            port,
            *DB,
            "psql",
            "-U",
            "lecturemind",
            "-d",
            "lecturemind",
            "-At",
            "-v",
            "ON_ERROR_STOP=1",
            "-c",
            statement,
        )

    counts = sql(" UNION ALL ".join(f"SELECT '{table}',count(*) FROM {table}" for table in TABLES))
    values = {name: int(value) for name, value in (row.split("|") for row in counts.splitlines())}
    expected = dict(row.split("|") for row in sql("SELECT file_key,sha FROM sources").splitlines())
    hashes = json.loads(stage.dc(record, project, port, *UTIL, "python", "-c", CHECK_FILES))
    stage.ensure(
        expected and all(hashes.get(k) == v for k, v in expected.items()),
        "Нет файлов либо SHA-256 не совпадает с БД",
    )
    return {
        "counts": values,
        "migration": sql("SELECT version_num FROM alembic_version"),
        "sha256": hashes,
    }


def transfer(
    record: stage.Record, project: str, port: int, path: Path, write: bool, *args: str
) -> None:
    cmd, env = stage.compose(record, project, port, *args)
    with path.open("xb" if write else "rb") as stream:
        subprocess.run(
            cmd,
            env=env,
            timeout=180,
            check=True,
            stdin=None if write else stream,
            stdout=stream if write else None,
        )


def digest(path: Path) -> str:
    with path.open("rb") as src:
        return hashlib.file_digest(src, "sha256").hexdigest()


def backup() -> None:
    record = stage.load("current")
    ident = uuid4().hex
    target = HOME / ident
    target.mkdir(mode=0o700, parents=True)
    refs = seed(record)
    start = time.monotonic()
    stage.dc(record, stage.STAGE, PORT, "stop", "--timeout", "40", "api", "worker")
    try:
        snapshot = inspect_data(record, stage.STAGE, PORT)
        transfer(
            record,
            stage.STAGE,
            PORT,
            target / "db.dump",
            True,
            *DB,
            "pg_dump",
            "-Fc",
            "-U",
            "lecturemind",
            "lecturemind",
        )
        transfer(
            record,
            stage.STAGE,
            PORT,
            target / "files.tar",
            True,
            *UTIL,
            "tar",
            "-C",
            "/data",
            "-cf",
            "-",
            ".",
        )
        archives = {name: digest(target / name) for name in ("db.dump", "files.tar")}
        manifest = {"image": record, "objects": snapshot, "refs": refs, "archives": archives}
        (target / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
        stage.save("snapshot", {"id": ident})
    finally:
        stage.dc(record, stage.STAGE, PORT, "up", "--no-build", "--wait", "--wait-timeout", "120")
    stage.event(
        "backup",
        status="PASS",
        sha=record["sha"],
        elapsed_s=round(time.monotonic() - start, 3),
        migration=snapshot["migration"],
        counts=snapshot["counts"],
        archives=archives,
        files=len(snapshot["sha256"]),
    )


def restore() -> None:
    start = time.monotonic()
    ident = stage.load("snapshot")["id"]
    stage.ensure(re.fullmatch("[0-9a-f]{32}", ident), "Недопустимый ID копии")
    target = HOME / ident
    manifest = json.loads((target / "manifest.json").read_text())
    record = manifest["image"]
    stage.ensure(record == stage.load("current"), "Нужна та же проверенная ревизия и конфигурация")
    for name in ("db.dump", "files.tar"):
        stage.ensure(
            digest(target / name) == manifest["archives"][name], "Нарушена целостность архива"
        )
    project = "lm-restore-" + uuid4().hex[:10]
    stage.ensure(
        not stage.run("docker", "volume", "ls", "-q", "--filter", "name=" + project),
        "Имя тома занято",
    )
    stage.dc(record, project, RECOVERY, "up", "-d", "--wait", "--wait-timeout", "120", "db")
    try:
        transfer(
            record,
            project,
            RECOVERY,
            target / "db.dump",
            False,
            *DB,
            "pg_restore",
            "--exit-on-error",
            "--no-owner",
            "-U",
            "lecturemind",
            "-d",
            "lecturemind",
        )
        transfer(
            record, project, RECOVERY, target / "files.tar", False, *UTIL, "python", "-c", UNPACK
        )
        restored = inspect_data(record, project, RECOVERY)
        stage.ensure(restored == manifest["objects"], "Объекты после восстановления отличаются")
        stage.launch(record, project, RECOVERY)
        with closing(login(RECOVERY, record)) as client:
            verify(client, manifest["refs"])
        elapsed = round(time.monotonic() - start, 3)
        stage.event(
            "restore",
            status="PASS" if elapsed <= 600 else "FAIL",
            sha=record["sha"],
            project=project,
            elapsed_s=elapsed,
            counts=restored["counts"],
            files=len(restored["sha256"]),
            verified=[
                "sha256",
                "relation_counts",
                "login",
                "KT-4",
                "message:101",
                "range:206",
                "decode:audio+video",
                "smoke",
            ],
        )
        stage.ensure(elapsed <= 600, "Превышено время восстановления")
    finally:
        stage.dc(record, project, RECOVERY, "down", "--timeout", "40")


if __name__ == "__main__":
    os.umask(0o077)
    stage.guard_local()
    {"backup": backup, "restore": restore}[sys.argv[1]]()
