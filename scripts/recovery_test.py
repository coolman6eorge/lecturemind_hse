"""AT-012, AT-021. Отказы только в новых локальных экземплярах API, БД и воркеров."""

import json
import os
import platform
import signal
import socket
import subprocess
import time
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from uuid import uuid4

import httpx
import psycopg
from load_test import HOST, PY, URL, await_ready, process
from psycopg import sql
from psycopg.rows import dict_row

Row = dict[str, Any]
DB = psycopg.Connection[Row]
SAMPLES = Path("tests/fixtures/samples")
SPEECH = SAMPLES / "06_speech_en.mp4"
WORKER = ["-m", "lecturemind.worker"]
API = "/api/v1"


def prepare(home: Path, sha: str) -> dict[str, str]:
    # Имя создаётся локально. При коллизии CREATE DATABASE прерывает запуск.
    with psycopg.connect(
        "postgresql://" + URL + "postgres",
        hostaddr=HOST,
        connect_timeout=4,
        autocommit=True,
        options="-c statement_timeout=15000",
    ) as db:
        db.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(home.name)))
    env = {k: v for k, v in os.environ.items() if not k.startswith(("LM_", "PG", "OPENROUTER_"))}
    env.update(
        PYTHONPATH="src",
        LM_DEMO="1",
        LM_AI="1",
        HF_HUB_OFFLINE="1",
        LM_MODELS=str(Path(".models").resolve()),
        LM_VERSION=sha,
        LM_STORAGE=str(home / "files"),
        DATABASE_URL="postgresql+psycopg://" + URL + home.name + "?hostaddr=127.0.0.1",
    )
    subprocess.run([PY, "-m", "alembic", "upgrade", "head"], check=True, timeout=60, env=env)
    subprocess.run([PY, "-m", "lecturemind.seed"], check=True, timeout=30, env=env)
    # Обе минуты содержат речь. Одинаковые слова на разных таймкодах ожидаемы.
    subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-nostdin",
            "-i",
            str(SPEECH),
            "-filter_complex",
            "[0:a]aresample=16000,asplit=2[a][b];[a]apad=whole_dur=65[a1];"
            "[a1][b]concat=n=2:v=0:a=1,apad=whole_dur=125[out]",
            "-map",
            "[out]",
            "-c:a",
            "pcm_s16le",
            str(home / "stream.mp4"),
        ],
        check=True,
        timeout=60,
    )
    return env


def post(c: httpx.Client, path: str, **body: Any) -> Row:
    return c.post(API + path, json=body).raise_for_status().json()


def create(c: httpx.Client, cid: int | None, files: dict[str, bytes]) -> str:
    items = [{"name": name, "size": len(data), "language": "en"} for name, data in files.items()]
    return "/imports/" + str(post(c, "/imports", course_id=cid, items=items)["id"])


def read(c: httpx.Client, path: str) -> Any:
    return c.get(API + path).raise_for_status().json()


def route(batch: str, item: Row) -> str:
    return f"{batch}/items/{item['id']}"


def put(c: httpx.Client, batch: str, item: Row, data: bytes, code: int = 202) -> Row:
    r = c.put(API + route(batch, item), files={"file": (Path(item["name"]).name, data)})
    assert r.status_code == code, r.text
    return r.json()


def interrupt(c: httpx.Client, path: str, data: bytes) -> Row:
    """Прервать настоящий multipart после половины тела файла, закрыв запись в TCP."""
    port = c.base_url.port
    assert port and c.base_url.host == HOST
    prefix = (
        b'--lm-test\r\nContent-Disposition: form-data; name="file"; filename="info.txt"\r\n'
        b"Content-Type: text/plain\r\n\r\n"
    )
    body = prefix + data + b"\r\n--lm-test--\r\n"
    partial = prefix + data[: len(data) // 2]
    headers = (
        f"PUT {API}{path} HTTP/1.1\r\nHost: {HOST}:{port}\r\nCookie: lm={c.cookies['lm']}\r\n"
        "Content-Type: multipart/form-data; boundary=lm-test\r\nConnection: close\r\n"
        f"Content-Length: {len(body)}\r\n\r\n"
    )
    with socket.create_connection((HOST, port), timeout=4) as wire:
        wire.sendall(headers.encode("ascii") + partial)
        wire.shutdown(socket.SHUT_WR)
        response = wire.recv(64)
    assert b" 2" not in response
    return {
        "body_expected": len(body),
        "body_sent": len(partial),
        "file_sent": len(partial) - len(prefix),
        "file_expected": len(data),
        "socket_eof": not response,
    }


def await_job(db: DB, jid: int, seconds: float = 60, **expected: Any) -> Row:
    until = time.monotonic() + seconds
    while time.monotonic() < until:
        row = db.execute(
            "SELECT id,state,step,offset_ms,attempts,token FROM jobs WHERE id=%s", (jid,)
        ).fetchone()
        assert row
        if all(row[k] == v for k, v in expected.items()):
            return row
        if row["state"] in ("failed", "succeeded"):
            break
        time.sleep(0.02 if seconds < 40 else 0.1)
    raise RuntimeError(f"Задача {jid} не достигла состояния {expected}")


def steps(db: DB, jid: int, first: int) -> list[Row]:
    records = db.execute(
        "SELECT step,attempt FROM steps WHERE job_id=%s ORDER BY id", (jid,)
    ).fetchall()
    assert [r["step"] for r in records] == [
        "validate",
        "parse",
        "index",
        "extract",
        "verify",
        "publish",
    ]
    assert [r["attempt"] for r in records] == [1] * first + [2] * (6 - first)
    return records


def categories(items: list[Row]) -> dict[str, int]:
    return dict(Counter((i["status"] if i["state"] == "accepted" else i["state"]) for i in items))


def batch_recovery(c: httpx.Client, db: DB, home: Path, env: dict[str, str], cid: int) -> Row:
    files = {
        "first.txt": b"checkpoint",
        "info.txt": b"12345678",
        "2026-03-15 140000.mp4": (home / "stream.mp4").read_bytes(),
    }
    batch = create(c, cid, files)
    a, b, d = read(c, batch)["items"]
    first = put(c, batch, a, files[a["name"]])
    small = files[b["name"]]
    result = interrupt(c, route(batch, b), small)
    broken = read(c, batch)["items"][1]
    result["tcp_state"] = broken["state"]
    assert broken["state"] == "waiting" and not broken["received"] and not broken["job_id"]
    # Отдельная проверка валидации длины у завершённого HTTP-запроса.
    short = put(c, batch, b, small[:4], 422)
    assert short["code"] == "partial"
    result["short_response"] = {"http": 422, "code": short["code"]}
    video = put(c, batch, d, files[d["name"]])
    jid = video["job_id"]
    path = f"/sources/{video['source_id']}/fragments"
    with process(WORKER, env, home / "first.log") as worker:
        old = await_job(db, jid, 35, state="running", step="parse", offset_ms=60000, attempts=1)
        at = time.monotonic()
        worker.kill()
        result["exit"] = worker.wait(timeout=5)
        assert result["exit"] == -signal.SIGKILL
    snapshot = read(c, batch)["items"]
    assert snapshot[0]["status"] == "ready" and snapshot[1]["state"] == "failed"
    assert snapshot[2]["job_state"] == "running" and not list((home / "files").glob("*.part"))
    result["partial"] = [
        {"item": i["id"], "bytes": i["received"], "state": i["state"], "job": i["job_state"]}
        for i in snapshot
    ]
    before = read(c, path)
    assert before and all(f["seq"] < 60000 for f in before)
    result["checkpoint_ids"] = [f["id"] for f in before]
    failed = [i for i in snapshot if i["state"] == "failed"]
    result["retried_items"] = [i["id"] for i in failed]
    assert result["retried_items"] == [b["id"]]
    put(c, batch, failed[0], small)
    post(c, batch + "/complete")
    with process(WORKER, env, home / "replacement.log"):
        new = await_job(db, jid, attempts=2)
        result["reclaimed_s"] = round(time.monotonic() - at, 3)
        assert result["reclaimed_s"] <= 60 and new["token"] and old["token"] != new["token"]
        result["resumed_ms"] = new["offset_ms"]
        assert new["offset_ms"] == old["offset_ms"] == 60000
        final = await_job(db, jid, state="succeeded")
        result["end_ms"] = final["offset_ms"]
        assert 124900 <= final["offset_ms"] <= 125100
        result["steps"] = steps(db, jid, 1)
        after = read(c, path)
        assert after[: len(before)] == before and len(after) > len(before)
        result["segments"] = [{"id": r["id"], "start_ms": r["seq"]} for r in after]
        assert len({f["seq"] for f in after}) == len(after)
        assert any(f["seq"] >= 60000 for f in after)
        final_items = read(c, batch)["items"]
        result["categories"] = categories(final_items)
        assert result["categories"] == {"ready": 3}
        assert (
            len({i["source_id"] for i in final_items}) == 3
            and final_items[0]["job_id"] == first["job_id"]
        )
        result["attempts"] = [read(c, f"/jobs/{i['job_id']}")["attempts"] for i in final_items]
        assert result["attempts"] == [1, 1, 2]
    events = [
        json.loads(line)
        for line in (home / "api.log").read_text().splitlines()
        if line.startswith("{")
    ]
    result["upload_trace"] = [e for e in events if e.get("route") == "/imports/{bid}/items/{iid}"]
    assert [e["status"] for e in result["upload_trace"]] == [202, 400, 422, 202, 202]
    return result


# Перед второй обработкой оставляем окно для доставки результата прежнего исполнителя.
# Функции выдачи и обработки настоящие, время в PostgreSQL не меняется.
CLAIMANT = """
from lecturemind.worker import claim, process
import time, sys
from pathlib import Path
until = time.monotonic() + 65
while not (j := claim()):
    if time.monotonic() > until:
        raise TimeoutError
    time.sleep(0.1)
while not Path(sys.argv[1]).exists():
    if time.monotonic() > until:
        raise TimeoutError
    time.sleep(0.05)
process(j)
"""


def telegram(c: httpx.Client, db: DB, home: Path, env: dict[str, str], cid: int) -> Row:
    p = SAMPLES / "01_telegram_json.zip"
    payload = p.read_bytes()
    batch = create(c, cid, {p.name: payload})
    original = put(c, batch, read(c, batch)["items"][0], payload)
    post(c, batch + "/complete")
    jid = original["job_id"]
    go = home / "proceed"
    # Холодный запуск даёт окно между фиксацией разбора и построением векторов.
    with process(
        ["-c", "from lecturemind.worker import tick; tick()"], env, home / "old.log"
    ) as old:
        prev = await_job(db, jid, 15, state="running", step="index", attempts=1)
        at = time.monotonic()
        old.send_signal(signal.SIGSTOP)
        try:
            with process(["-c", CLAIMANT, str(go)], env, home / "new.log") as new:
                recovered = await_job(db, jid, attempts=2)
                elapsed = round(time.monotonic() - at, 3)
                assert (
                    elapsed <= 60
                    and recovered["token"] != prev["token"]
                    and recovered["step"] == "index"
                )
                old.send_signal(signal.SIGCONT)
                assert old.wait(timeout=10) == 0
                state = await_job(db, jid, 1, state="running", step="index", attempts=2)
                assert state["token"] == recovered["token"]
                interim = read(c, f"/jobs/{jid}")
                assert not interim["finished"]
                go.touch()
                assert new.wait(timeout=25) == 0
        finally:
            if old.poll() is None:
                old.send_signal(signal.SIGCONT)
    await_job(db, jid, 2, state="succeeded", attempts=2)
    result: Row = {
        "reclaimed_s": elapsed,
        "token_changed": True,
        "after_old_return": interim,
        "steps": steps(db, jid, 2),
    }
    snapshots = []
    duplicates = []
    for n in range(3):
        if n:
            copy = create(c, cid, {f"copy{n}.zip": payload})
            r = put(c, copy, read(c, copy)["items"][0], payload)
            assert r["state"] == "duplicate" and r["job_id"] == jid
            duplicates.append(post(c, copy + "/complete")["items"][0]["state"])
        snapshot = db.execute("""SELECT (SELECT count(*) FROM revisions) AS revisions,
        (SELECT max(revision) FROM revisions) AS max_revision,
        (SELECT count(*) FROM assignments) AS assignments,
        (SELECT max(version) FROM assignments) AS max_version,
        (SELECT count(*) FROM claims) AS claims,(SELECT count(*) FROM evidence) AS evidence""").fetchone()
        assert snapshot and snapshot["max_revision"] == snapshot["max_version"] == 1
        assert snapshot["assignments"] == 6 and snapshot["revisions"] == 7
        snapshots.append(snapshot)
    assert snapshots[0] == snapshots[1] == snapshots[2]
    result["versions"] = snapshots
    result["copies"] = duplicates
    result["retry_completed"] = c.post(f"{API}/jobs/{jid}/retry").status_code
    assert result["retry_completed"] == 409
    return result


def cancellation(c: httpx.Client, home: Path, env: dict[str, str], db: DB, cid: int) -> Row:
    files = {p.name: p.read_bytes() for p in (SPEECH, SAMPLES / "07_silence.mp4")}
    batch = create(c, cid, files)
    a, b = [put(c, batch, i, files[i["name"]]) for i in read(c, batch)["items"]]
    post(c, batch + "/complete")
    voice, quiet = a["job_id"], b["job_id"]
    assert post(c, f"/jobs/{quiet}/cancel")["state"] == "cancelled"
    assert post(c, f"/jobs/{quiet}/retry")["state"] == "queued"
    with process(WORKER, env, home / "cancel.log"):
        await_job(db, voice, 15, state="running", step="parse")
        assert post(c, f"/jobs/{voice}/cancel")["state"] == "cancelled"
        # Один воркер. Готовность следующей задачи означает выход из обработки предыдущей.
        await_job(db, quiet, state="succeeded")
        state = read(c, f"/jobs/{voice}")
        assert state["state"] == "cancelled" and not read(c, f"/sources/{a['source_id']}/fragments")
        intermediate = categories(read(c, batch)["items"])
        assert intermediate == {"cancelled": 1, "NO_SPEECH": 1}
        assert post(c, f"/jobs/{voice}/retry")["id"] == voice
        await_job(db, voice, state="succeeded")
        final = categories(read(c, batch)["items"])
        assert final == {"ready": 1, "NO_SPEECH": 1}
        parts = read(c, f"/sources/{a['source_id']}/fragments")
        assert parts
        return {
            "after_late_result": state,
            "late_segments": 0,
            "before_retry": intermediate,
            "after_retry": final,
            "segments": len(parts),
        }


def unavailable(c: httpx.Client, home: Path, env: dict[str, str], db: DB) -> Row:
    """Настоящий отказ чтения модели только у нового тестового воркера."""
    cid = post(c, "/courses", name="Проверка зависимости", semester="Осень 2026")["id"]
    batch = create(c, cid, {SPEECH.name: SPEECH.read_bytes()})
    item = put(c, batch, read(c, batch)["items"][0], SPEECH.read_bytes())
    post(c, batch + "/complete")
    jid = item["job_id"]
    start = time.monotonic()
    delays = []
    with process(WORKER, {**env, "LM_MODELS": str(home / "no-weights")}, home / "unavailable.log"):
        for n in (1, 2):
            await_job(db, jid, 15, state="retry_wait", attempts=n)
            delays.append(round(time.monotonic() - start, 3))
        await_job(db, jid, 15, state="failed", attempts=3)
        terminal = read(c, f"/jobs/{jid}")
        delays.append(round(time.monotonic() - start, 3))
        assert not read(c, f"/sources/{item['source_id']}/fragments")
    assert post(c, f"/jobs/{jid}/retry")["id"] == jid
    with process(WORKER, env, home / "restored.log"):
        await_job(db, jid, state="succeeded")
        assert read(c, f"/sources/{item['source_id']}/fragments")
    return {"failure_times_s": delays, "terminal": terminal, "restored": read(c, f"/jobs/{jid}")}


def rules(c: httpx.Client, db: DB, home: Path, env: dict[str, str]) -> Row:
    ids = []
    created = []
    for folder in ("Архитектура", "Математика"):
        ids.append(post(c, "/courses", name=folder, semester="Осень 2026")["id"])
        created.append(post(c, "/rules", course_id=ids[-1], pattern=folder)["id"])
    files = {
        "Архитектура/guide.txt": b"architecture",
        "Математика/guide.txt": b"math",
        "Архитектура/Математика/both.txt": b"PRIVATE_INBOX",
    }
    batch = create(c, None, files)
    with process(WORKER, env, home / "rules.log"):
        for i in read(c, batch)["items"]:
            put(c, batch, i, files[i["name"]])
        a, b, d = post(c, batch + "/complete")["items"]
        for item in (a, b):
            await_job(db, item["job_id"], state="succeeded")
        assert [a["course_id"], b["course_id"]] == ids
        assert (
            d["state"] == "review" and not d["job_id"] and not d["course_id"] and not d["source_id"]
        )
        assert [len(read(c, f"/courses/{cid}/sources")) for cid in ids] == [1, 1]
        assert not db.execute("SELECT id FROM fragments WHERE text='PRIVATE_INBOX'").fetchall()
        before = categories(read(c, batch)["items"])
        with httpx.Client(base_url=c.base_url, trust_env=False, timeout=5) as guest:
            post(guest, "/sessions", login="guest", password="guest-demo")
            access = guest.get(API + batch).status_code
            assert access == 404 and not read(guest, "/imports")
        assigned = post(c, route(batch, d) + "/assign", course_id=ids[1])
        await_job(db, assigned["job_id"], state="succeeded")
        assert [len(read(c, f"/courses/{cid}/sources")) for cid in ids] == [1, 2]
        assert read(c, f"/sources/{assigned['source_id']}/fragments")[0]["text"] == "PRIVATE_INBOX"
        for rid in created:
            c.delete(f"{API}/rules/{rid}").raise_for_status()
        assert not read(c, "/rules")
        return {
            "automatic": ids,
            "reason": d["reason"],
            "guest_http": access,
            "before_assignment": before,
            "pending_index_entries": 0,
            "after_assignment": categories(read(c, batch)["items"]),
            "assigned_to": ids[1],
        }


def main() -> None:
    if not __debug__:
        raise RuntimeError("Запустите проверку без флага -O")
    sha = subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip()
    name = "lm_recovery_" + uuid4().hex[:16]
    out = Path("artifacts/recovery") / name
    home = Path(".local/recovery") / name
    home.mkdir(parents=True, mode=0o700)
    out.mkdir(parents=True)
    print(out, flush=True)
    report: Row = {
        "sha": sha,
        "date": datetime.now(timezone.utc).isoformat(),
        "db": name,
        "platform": platform.platform(),
        "python": platform.python_version(),
    }
    env = prepare(home, sha)
    with socket.socket() as sock:
        sock.bind((HOST, 0))
        sock.listen()
        fd = sock.fileno()
        args = [
            "-c",
            "import socket, sys, uvicorn; s=socket.socket(fileno=int(sys.argv[1])); "
            "config=uvicorn.Config('lecturemind.api:app',access_log=False,log_level='warning'); "
            "uvicorn.Server(config).run(sockets=[s])",
            str(fd),
        ]
        with (
            process(args, env, home / "api.log", (fd,)) as api,
            httpx.Client(
                base_url=f"http://{HOST}:{sock.getsockname()[1]}", trust_env=False, timeout=8
            ) as c,
            psycopg.connect(
                "postgresql://" + URL + name,
                hostaddr=HOST,
                autocommit=True,
                connect_timeout=4,
                options="-c statement_timeout=3000",
                row_factory=dict_row,
            ) as db,
        ):
            report["ready"] = await_ready(c, sha, api)
            report["postgres"] = db.info.server_version
            post(c, "/sessions", login="student", password="student-demo")
            cid = post(c, "/courses", name="Испытание", semester="Осень 2026")["id"]
            report["batch"] = batch_recovery(c, db, home, env, cid)
            print("AT-021. Передача и SIGKILL проверены.", flush=True)
            report["telegram"] = telegram(c, db, home, env, cid)
            print("AT-012. Возврат прежнего исполнителя проверен.", flush=True)
            report["cancel"] = cancellation(c, home, env, db, cid)
            report["rules"] = rules(c, db, home, env)
            report["unavailable"] = unavailable(c, home, env, db)
            report["jobs"] = db.execute(
                "SELECT id,source_id,state,attempts,offset_ms FROM jobs ORDER BY id"
            ).fetchall()
            assert all(j["state"] == "succeeded" for j in report["jobs"])
    report["finished"] = datetime.now(timezone.utc).isoformat()
    (out / "result.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
    print("AT-012 и AT-021 выполнены", flush=True)


if __name__ == "__main__":
    main()
