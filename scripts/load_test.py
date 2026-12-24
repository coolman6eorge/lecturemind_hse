"""AT-013. Локальный изолированный прогон NFR-001/002/005.

Стенд намеренно не принимает URL, имён БД и токенов через аргументы.
Любая попытка создаёт новые каталог, БД и сокет, старые данные не удаляются.
"""

import csv
import json
import math
import os
import platform
import secrets
import socket
import subprocess
import sys
import time
from collections import Counter
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from uuid import uuid4

import httpx
import psutil  # type: ignore[import-untyped]  # В psutil 7.2.2 нет py.typed.
import psycopg
from psycopg import sql

Row = dict[str, Any]
JOBS = 1000
WARM = 30
SECONDS = 300
RATE = 10
HOST = "127.0.0.1"
MARKER = "LM_SYNTHETIC_PROBE"
PY = sys.executable
URL = "lecturemind:lecturemind@127.0.0.1:55432/"


def csv_rows(path: Path, data: list[Row]) -> None:
    with path.open("x", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=data[0].keys())
        writer.writeheader()
        writer.writerows(data)


def quantiles(records: list[float]) -> Row:
    ordered = sorted(records)
    return {f"p{q}": round(ordered[math.ceil(q * len(ordered) / 100) - 1], 3) for q in (50, 95, 99)}


def database(name: str) -> str:
    if not name.startswith("lm_load_") or len(name) != 24:
        raise ValueError("Разрешена только новая синтетическая база lm_load")
    with psycopg.connect(
        "postgresql://" + URL + "postgres",
        hostaddr=HOST,
        connect_timeout=4,
        autocommit=True,
        options="-c statement_timeout=15000",
    ) as db:
        db.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
    return URL + name


def standby(env: dict[str, str], home: Path) -> Path:
    subprocess.run([PY, "-m", "alembic", "upgrade", "head"], check=True, timeout=60, env=env)
    subprocess.run([PY, "-m", "lecturemind.seed"], check=True, timeout=30, env=env)
    audio = home / "one-hour.mp4"
    # Час PCM в MP4 — около 115 МБ. Несжатый поток позволяет измерить чтение по частям.
    subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-nostdin",
            "-f",
            "lavfi",
            "-i",
            "anullsrc=channel_layout=mono:sample_rate=16000",
            "-t",
            "3600",
            "-c:a",
            "pcm_s16le",
            "-movflags",
            "+faststart",
            "-f",
            "mp4",
            str(audio),
        ],
        check=True,
        timeout=120,
    )
    return audio


@contextmanager
def process(
    args: list[str], env: dict[str, str], log: Path, fds: tuple[int, ...] = ()
) -> Iterator[subprocess.Popen[bytes]]:
    with log.open("xb") as stream:
        child = subprocess.Popen(
            [PY, "-u", *args],
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=stream,
            stderr=subprocess.STDOUT,
            pass_fds=fds,
        )
        try:
            yield child
        finally:
            if child.poll() is None:
                child.terminate()
                try:
                    child.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    child.kill()
                    child.wait(timeout=5)


def await_ready(c: httpx.Client, sha: str, api: subprocess.Popen[bytes]) -> Row:
    until = time.monotonic() + 30
    while time.monotonic() < until and api.poll() is None:
        try:
            resp = c.get("/health/ready", timeout=1)
        except httpx.TransportError:
            time.sleep(0.2)
            continue
        if resp.status_code == 200:
            record = resp.json()
            if record["version"] != sha or not record["demo"]:
                raise RuntimeError("Неверный тестовый сервер")
            return record
        time.sleep(0.2)
    raise RuntimeError("Не дождались готовности Uvicorn")


def prepare(c: httpx.Client, path: Path) -> tuple[list[Row], Row]:
    c.post(
        "/api/v1/sessions", json={"login": "student", "password": "student-demo"}
    ).raise_for_status()
    # Разные курсы одного студента. Данные прогрева не выходят за их пределы.
    paths = []
    for group in range(50):
        cid = (
            c.post("/api/v1/courses", json={"name": f"{MARKER}_{group}", "semester": "Нагрузка"})
            .raise_for_status()
            .json()["id"]
        )
        paths.append(f"/api/v1/courses/{cid}/sources")
    url = paths[0]
    sent = []
    with path.open("rb") as stream:
        for i in range(JOBS):
            url = paths[i % len(paths)]
            file = (
                ("2026-03-15 140000.mp4", stream)
                if not i
                else (f"test{i}.txt", f"{MARKER} {i}".encode())
            )
            start = time.monotonic()
            resp = c.post(url, files={"file": file}, timeout=90 if not i else 5)
            elapsed = 1000 * (time.monotonic() - start)
            resp.raise_for_status()
            body = resp.json()
            if resp.status_code != 202 or body["state"] != "accepted":
                raise RuntimeError("Файл не получил независимую задачу")
            sent.append(
                {
                    "job": body["job_id"],
                    "source": body["source_id"],
                    "request_id": resp.headers["x-request-id"],
                    "ms": round(elapsed, 3),
                }
            )
    if len({r["job"] for r in sent}) != JOBS:
        raise RuntimeError("Неверная мощность набора")
    overflow = c.post(url, files={"file": ("extra.txt", b"EXTRA")})
    return sent, {"status": overflow.status_code, "code": overflow.json().get("code")}


def request(c: httpx.Client, item: Row, n: int, due: float) -> Row:
    begin = time.monotonic()
    status = 0
    error = ""
    rid = ""
    state = ""
    try:
        resp = c.get(f"/api/v1/jobs/{item['job']}", timeout=2)
        status = resp.status_code
        rid = resp.headers.get("x-request-id", "")
        record = resp.json()
        state = record.get("state", "")
        if status != 200 or not rid or state not in {"queued", "running", "succeeded"}:
            error = "status"
        elif (
            record["id"] != item["job"]
            or record["request_id"] != item["request_id"]
            or record["source_id"] != item["source"]
        ):
            error = "mismatch"
    except (httpx.HTTPError, ValueError, TypeError, KeyError) as e:
        error = type(e).__name__
    return {
        "n": n,
        "job": item["job"],
        "phase": "warm" if n < WARM * RATE else "measure",
        "lag_ms": round((begin - due) * 1000, 3),
        "ms": round(1000 * (time.monotonic() - begin), 3),
        "status": status,
        "state": state,
        "error": error,
        "request_id": rid,
    }


def usage(proc: psutil.Process) -> tuple[float, float]:
    elapsed = proc.cpu_times()
    return round(elapsed.user + elapsed.system, 4), round(proc.memory_info().rss / (2**20), 3)


def snapshot(
    api: psutil.Process, worker: psutil.Process, db: psycopg.Connection, start: float
) -> Row:
    api_cpu, api_rss = usage(api)
    work_cpu, work_rss = usage(worker)
    stats = db.execute(
        """SELECT count(*) FILTER(WHERE state='queued'),count(*) FILTER(WHERE state='running'),
        count(*) FILTER(WHERE state='succeeded'),max(offset_ms) FROM jobs"""
    ).fetchone()
    if stats is None:
        raise RuntimeError("Статистика очереди недоступна")
    queue, active, done, offset = stats
    return {
        "s": round(time.monotonic() - start, 3),
        "api_cpu_s": api_cpu,
        "api_mib": api_rss,
        "worker_cpu_s": work_cpu,
        "worker_mib": work_rss,
        "queue": queue,
        "active": active,
        "succeeded": done,
        "stream_ms": offset,
    }


def measure(
    c: httpx.Client,
    api: psutil.Process,
    env: dict[str, str],
    db: psycopg.Connection,
    home: Path,
    sent: list[Row],
) -> tuple[list[Row], list[Row], float]:
    pending = []
    samples = []
    with ThreadPoolExecutor(max_workers=24) as pool:
        start = time.monotonic()
        for n in range(WARM * RATE):
            due = start + n / RATE
            time.sleep(max(0, due - time.monotonic()))
            pending.append(pool.submit(request, c, sent[n], n, due))
        time.sleep(max(0, start + WARM - time.monotonic()))
        with process(["-m", "lecturemind.worker"], env, home / "worker.log") as child:
            worker = psutil.Process(child.pid)
            begin = time.monotonic()
            for i in range(SECONDS * RATE):
                due = begin + i / RATE
                time.sleep(max(0, due - time.monotonic()))
                pending.append(pool.submit(request, c, sent[i % JOBS], i + WARM * RATE, due))
                if i % 5 == 0:
                    samples.append(snapshot(api, worker, db, begin))
            time.sleep(max(0, begin + SECONDS - time.monotonic()))
            reads = [future.result(timeout=5) for future in pending]
            elapsed = time.monotonic() - begin
            samples.append(snapshot(api, worker, db, begin))
    return reads, samples, elapsed


def log_trace(home: Path, out: Path, sent: list[Row], reads: list[Row], secret: str) -> Row:
    raw = (home / "api.log").read_text() + "\n" + (home / "worker.log").read_text()
    if any(x in raw for x in [secret, MARKER, "student-demo", "one-hour.mp4", "test12.txt"]):
        raise RuntimeError("Содержимое или секрет попали в журнал. Копирование остановлено.")
    logs = [json.loads(line) for line in raw.splitlines() if line.startswith("{")]
    api = {
        line["request_id"]
        for line in logs
        if line.get("request_id") == line.get("correlation_id") and "route" in line
    }
    jobs = {
        (row["job_id"], row["request_id"])
        for row in logs
        if row.get("job_id") and row["request_id"] == row.get("correlation_id")
    }
    (out / "trace.ndjson").write_text("".join(json.dumps(obj) + "\n" for obj in logs))
    return {
        "get": sum(r["request_id"] in api for r in reads),
        "submit_to_job": sum(
            r["request_id"] in api and (r["job"], r["request_id"]) in jobs for r in sent
        ),
    }


def metrics(c: httpx.Client, path: Path, token: str) -> dict[str, float]:
    r = c.get("/metrics", headers={"Authorization": "Bearer " + token}).raise_for_status()
    if any(x in r.text for x in [MARKER, token, "student-demo", "test12.txt", "user_id"]):
        raise RuntimeError("Обнаружены чувствительные метки метрик")
    path.write_text(r.text)
    return {
        line.split()[0]: float(line.split()[1])
        for line in r.text.splitlines()
        if line.startswith("lm_") and "{" not in line
    }


def queued_times(db: psycopg.Connection, out: Path) -> Row:
    records = db.execute("""SELECT j.id, j.offset_ms, s.status,
        EXTRACT(epoch FROM min(t.recorded)-j.created),
        EXTRACT(epoch FROM j.finished-min(t.recorded))
        FROM jobs j JOIN sources s ON s.id=j.source_id LEFT JOIN steps t ON t.job_id=j.id
        GROUP BY j.id,s.status ORDER BY j.id""").fetchall()
    rows = [
        {
            "job": jid,
            "offset": offset,
            "status": status,
            "wait_s": float(wait) if wait is not None else None,
            "work_s": float(work) if work is not None else None,
        }
        for jid, offset, status, wait, work in records
    ]
    csv_rows(out / "jobs.csv", rows)
    return {
        "wait_s": quantiles([r["wait_s"] for r in rows if r["wait_s"] is not None]),
        "text_work_ms": quantiles(
            [r["work_s"] * 1000 for r in rows[1:] if r["work_s"] is not None]
        ),
        "stream": rows[0],
    }


def summary(samples: list[Row], reads: list[Row], elapsed: float) -> Row:
    measured = [r for r in reads if r["phase"] == "measure"]
    elapsed_cpu = samples[-1]["s"] - samples[0]["s"]
    return {
        "warm_s": WARM,
        "window_s": round(elapsed, 4),
        "scheduled_rps": RATE,
        "rps": round(len(measured) / elapsed, 5),
        "n": len(measured),
        "errors": sum(bool(r["error"]) for r in measured),
        "status": dict(Counter(r["status"] for r in measured)),
        "latency_ms": quantiles([r["ms"] for r in measured]),
        "start_lag_ms": quantiles([r["lag_ms"] for r in measured]),
        "workers_peak": max(s["active"] for s in samples),
        "processes": {
            label: {
                "cpu_percent_of_core": round(
                    100
                    * (samples[-1][label + "_cpu_s"] - samples[0][label + "_cpu_s"])
                    / elapsed_cpu,
                    3,
                ),
                "peak_mib": max(s[label + "_mib"] for s in samples),
            }
            for label in ["api", "worker"]
        },
    }


def check(report: Row) -> dict[str, bool]:
    perf = report["get"]
    return {
        "NFR-001": perf["n"] == SECONDS * RATE
        and perf["rps"] >= 9.99
        and perf["errors"] / perf["n"] < 0.01
        and perf["latency_ms"]["p95"] <= 300,
        "saturation": report["overflow"] == {"status": 429, "code": "queue"}
        and report["initial"]["lm_queue"] == JOBS,
        "worker": perf["workers_peak"] == 1
        and report["completed"] == JOBS
        and report["final"]["lm_errors"] == 0
        and report["final"]["lm_queue"] == 0,
        "stream": report["times"]["stream"]["offset"] == 3600000
        and report["times"]["stream"]["status"] == "NO_SPEECH",
        "metrics": report["anonymous"] == 403 and report["final"]["lm_jobs"] == JOBS,
        "trace": report["trace"]["get"] == (WARM + SECONDS) * RATE
        and report["trace"]["submit_to_job"] == JOBS,
    }


def main() -> None:
    sha = subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip()
    run = "lm_load_" + uuid4().hex[:16]
    out = Path("artifacts/load") / run
    home = Path(".local/load") / run
    out.mkdir(parents=True)
    home.mkdir(parents=True, mode=0o700)
    token = secrets.token_urlsafe(32)
    address = database(run)
    env = {k: v for k, v in os.environ.items() if not k.startswith(("LM_", "PG", "OPENROUTER_"))}
    env.update(
        PYTHONPATH="src",
        LM_DEMO="1",
        LM_AI="0",
        LM_QUEUE=str(JOBS),
        LM_METRICS_TOKEN=token,
        LM_VERSION=sha,
        LM_STORAGE=str(home / "files"),
        DATABASE_URL="postgresql+psycopg://" + address + "?hostaddr=127.0.0.1",
    )
    report: Row = {
        "sha": sha,
        "date": datetime.now(timezone.utc).isoformat(),
        "db": run,
        "platform": platform.platform(),
        "python": platform.python_version(),
        "cores": psutil.cpu_count(),
        "ram_mib": psutil.virtual_memory().total / (2**20),
    }
    print(out, flush=True)
    audio = standby(env, home)
    report["media_bytes"] = audio.stat().st_size
    with socket.socket() as sock:
        sock.bind((HOST, 0))
        sock.listen()
        fd = sock.fileno()
        args = [
            "-c",
            "import socket, sys, uvicorn; "
            "s=socket.socket(fileno=int(sys.argv[1])); "
            "config=uvicorn.Config('lecturemind.api:app',access_log=False,log_level='warning'); "
            "uvicorn.Server(config).run(sockets=[s])",
            str(fd),
        ]
        with (
            process(args, env, home / "api.log", (fd,)) as api,
            httpx.Client(
                base_url=f"http://{HOST}:{sock.getsockname()[1]}",
                trust_env=False,
                timeout=5,
                follow_redirects=False,
            ) as c,
            psycopg.connect(
                "postgresql://" + address,
                hostaddr=HOST,
                autocommit=True,
                connect_timeout=4,
                options="-c statement_timeout=3000",
            ) as db,
        ):
            report["ready"] = await_ready(c, sha, api)
            report["postgres"] = db.info.server_version
            report["anonymous"] = c.get("/metrics").status_code
            sent, report["overflow"] = prepare(c, audio)
            csv_rows(out / "submit.csv", sent)
            report["initial"] = metrics(c, out / "before.prom", token)
            report["submit_ms"] = quantiles([r["ms"] for r in sent[1:]])
            report["stream_upload_ms"] = sent[0]["ms"]
            print("Прогрев 30 с и измерение 300 с", flush=True)
            reads, samples, elapsed = measure(c, psutil.Process(api.pid), env, db, home, sent)
            csv_rows(out / "requests.csv", reads)
            csv_rows(out / "resources.csv", samples)
            report["get"] = summary(samples, reads, elapsed)
            report["completed"] = samples[-1]["succeeded"]
            report["times"] = queued_times(db, out)
            report["final"] = metrics(c, out / "after.prom", token)
    report["trace"] = log_trace(home, out, sent, reads, token)
    report["checks"] = check(report)
    (out / "summary.json").write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n")
    print(report["checks"])
    if not all(report["checks"].values()):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
