"""Независимый запуск на PostgreSQL без доступа к рабочему каталогу файлов."""

import argparse
import hashlib
import io
import json
import os
import platform
import subprocess
import time
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4
from zipfile import ZipFile

import psycopg
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient

from .media import experiment
from .scoring import ROOT, Fact, Row, datasets, deadlines, gates, summarize, supports


def setup() -> TestClient:
    server = "lecturemind:lecturemind@127.0.0.1:55432/"
    for name in list(os.environ):
        if name.startswith("OPENROUTER_"):
            del os.environ[name]
    os.environ.update(
        LM_LLM_PROVIDER="local",
        DATABASE_URL="postgresql+psycopg://" + server + "lm_eval",
        LM_STORAGE=".local/eval",
        LM_AI="1",
        LM_DEMO="1",
        HF_HUB_OFFLINE="1",
    )
    with psycopg.connect("postgresql://" + server + "postgres", autocommit=True) as db:
        if not db.execute("SELECT 1 FROM pg_database WHERE datname='lm_eval'").fetchone():
            db.execute("CREATE DATABASE lm_eval")
    from lecturemind.api import app
    from lecturemind.db import engine, storage
    from lecturemind.seed import seed

    if engine.url.database != "lm_eval" or storage != Path(".local/eval").resolve():
        raise RuntimeError("Нужен изолированный экземпляр lm_eval")
    command.upgrade(Config("alembic.ini"), "head")
    seed()
    c = TestClient(app, base_url="http://testserver/api/v1/")
    c.post("sessions", json={"login": "student", "password": "student-demo"}).raise_for_status()
    return c


def drain() -> None:
    from lecturemind.worker import tick

    for _ in range(250):
        if not tick():
            return
    raise RuntimeError("Не удалось дождаться результатов")


def course(client: TestClient, name: str) -> str:
    cid = (
        client.post(
            "courses", json={"name": name + " " + uuid4().hex[:8], "semester": "Проверка 2026"}
        )
        .raise_for_status()
        .json()["id"]
    )
    return f"courses/{cid}"


def chat(data: Row) -> bytes:
    buffer = io.BytesIO()
    messages = [
        {
            "date": data["date"],
            "type": "message",
            "from": "Ведущий",
            "from_id": "t1",
            "id": int(mid),
            "text": body,
        }
        for mid, body in data["sources"].items()
    ]
    with ZipFile(buffer, "w") as archive:
        archive.writestr(
            "result.json",
            json.dumps({"id": data["chat"], "messages": messages}, ensure_ascii=False),
        )
    return buffer.getvalue()


def import_course(c: TestClient, data: Row) -> tuple[str, int]:
    url = course(c, data["course"])
    c.put(
        url + "/trusted-authors", json={"chat_id": str(data["chat"]), "author_id": "t1"}
    ).raise_for_status()
    received = (
        c.post(url + "/sources", files={"file": ("chat.zip", chat(data))}).raise_for_status().json()
    )
    drain()
    job = c.get(received["url"].removeprefix("/api/v1/")).raise_for_status().json()
    if job["state"] != "succeeded":
        raise RuntimeError(job["error"])
    return url, received["source_id"]


def cites(result: Row) -> list[tuple[str, Row]]:
    return [(cl["text"], cite) for cl in result["claims"] for cite in cl["citations"]]


def observations(c: TestClient, url: str, sid: int, label: Row) -> Row:
    row: Row = {
        "id": label["id"],
        "q": label["q"],
        "ms": {},
        "refs": list(label["refs"]),
        "expected": label["status"],
        "citations": [],
    }
    for mode in ["text", "hybrid", "question"]:
        start = time.monotonic()
        path = "/questions" if mode == "question" else "/search"
        result = (
            c.post(
                url + path,
                json={"question": label["q"], "mode": "text" if mode == "text" else "hybrid"},
            )
            .raise_for_status()
            .json()
        )
        row["ms"][mode] = round(1000 * (time.monotonic() - start), 2)
        if mode != "question":
            row[mode] = [
                str(r["locator"]["message_id"]) for _, r in cites(result) if r["source_id"] == sid
            ]
            continue
        row.update(
            status=result["status"],
            generated=result.get("generated", False),
            answer=result["answer"],
        )
        for claim, ref in cites(result):
            response = c.get(f"fragments/{ref['fragment_id']}/context")
            ok = (
                response.status_code == 200
                and response.json()["source_id"] == sid == ref["source_id"]
                and response.json()["locator"] == ref["locator"]
                and ref["quote"] in response.json()["text"]
            )
            semantic = ref["source_id"] == sid and supports(
                ref, claim, label["refs"] | label.get("context", {})
            )
            row["citations"].append(
                {
                    "message": str(ref["locator"]["message_id"]),
                    "quote": ref["quote"],
                    "opens": ok,
                    "semantic": semantic,
                }
            )
    return row


def split(c: TestClient, name: str) -> Row:
    expected: set[Fact] = set()
    predicted: set[Fact] = set()
    questions: list[Row] = []
    for data in datasets():
        if data["split"] != name:
            continue
        url, sid = import_course(c, data)
        expected.update(
            (data["course"], d["task"], d["event"], d["value"], d["precision"])
            for d in data["deadlines"]
        )
        for task in c.get(url + "/assignments").raise_for_status().json():
            for item in task["claims"]:
                if item["attribute"] == "deadline" and item["value"]:
                    predicted.add(
                        (
                            data["course"],
                            task["title"],
                            item["attribute"],
                            item["value"],
                            item["precision"],
                        )
                    )
        questions.extend(observations(c, url, sid, q) for q in data["questions"])
    return {
        "dates": deadlines(expected, predicted),
        "metrics": summarize(questions),
        "raw": questions,
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--dev", action="store_true")
    group.add_argument("--media-only", action="store_true")
    parser.add_argument("--out", type=Path, default=Path("artifacts/evaluation.json"))
    args = parser.parse_args()
    client = setup()
    from lecturemind import ai

    report: Row = {
        "utc": datetime.now(timezone.utc).isoformat(),
        "git": subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip(),
        "platform": platform.platform(),
        "code_dirty": bool(
            subprocess.check_output(
                [
                    "git",
                    "status",
                    "--porcelain",
                    "--",
                    "src/lecturemind",
                    "evaluations/*.py",
                    "migrations",
                    "requirements*.txt",
                ],
                text=True,
            )
        ),
        "ffmpeg": subprocess.check_output(["ffmpeg", "-version"], text=True).splitlines()[0],
        "python": platform.python_version(),
        "models": [ai.ASR_MODEL, ai.EMBED_MODEL, ai.LLM_MODEL],
        "prompt": ai.PROMPT,
        "dataset_sha256": hashlib.sha256((ROOT / "dataset.sha256").read_bytes()).hexdigest(),
    }
    if not args.media_only:
        report["dev"] = split(client, "dev")
    if not args.dev:
        report["media"] = experiment(client)
    if not args.dev and not args.media_only:
        report["holdout"] = split(client, "holdout")
        report["checks"] = gates(report["holdout"], report["media"])
    client.delete("sessions/current").raise_for_status()
    client.close()
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n")
    print(args.out)
    if report.get("checks"):
        print(json.dumps(report["checks"]))
        if not all(report["checks"].values()):
            raise SystemExit(1)


if __name__ == "__main__":
    main()
