"""US-002/010/011. Независимые передачи, карантин и фиксация партии."""

import hashlib
import os
import shutil
import threading
import time
from pathlib import Path
from typing import IO
from uuid import uuid4
from zipfile import ZipFile

from .db import Connection, Problem, Row, course, encode, engine, first, need, rows, storage
from .ingestion import archive, ignored
from .schedule import group, infer

MIB = 1024**2
LIMITS = {"mp4": 4096, "zip": 8192, "pdf": 64, "txt": 8, "srt": 8, "vtt": 8}
MAX_ITEMS = 100
MAX_TOTAL = 32768 * MIB
TRANSFERS = threading.BoundedSemaphore(int(os.getenv("LM_TRANSFERS", "2")))


def mark_fallback(db: Connection, records: list[Row], *, key: str = "job_id") -> None:
    """Проверяем все предупреждения страницы одним запросом по доступным заданиям."""
    ids = [r[key] for r in records if r["error"] is not None]
    matches = set()
    if ids:
        # У старых заданий вместо счётчика есть только текст предупреждения.
        found = rows(
            db,
            """SELECT j.id, j.error FROM jobs j JOIN sources s ON s.id=j.source_id
               WHERE j.id=ANY(:ids) AND j.state='succeeded' AND s.status='ready'
                 AND j.error IS NOT NULL AND COALESCE(
                   (SELECT (stats->>'fallback_fragments')::int > 0 FROM steps
                    WHERE job_id=j.id AND step='extract' AND stats->>'warning'=j.error
                    ORDER BY id DESC LIMIT 1),
                   j.error LIKE :legacy)""",
            ids=ids,
            legacy="%Материал дополнительно разобран правилами.",
        )
        matches = {(r["id"], r["error"]) for r in found}
    for record in records:
        record["analysis_fallback"] = (record[key], record["error"]) in matches


def limits(name: str, size: int) -> str:
    ext = Path(name).suffix.lower()[1:]
    if ext not in LIMITS:
        raise Problem(415, "Формат файла не поддерживается", "format")
    if size < 1 or size > LIMITS[ext] * MIB:
        raise Problem(413, "Недопустимый размер файла", "size")
    if shutil.disk_usage(storage).free < size + 512 * MIB:
        raise Problem(507, "Недостаточно места для файла", "disk")
    return ext


def preview(db: Connection, user: int, cid: int | None, opt: Row) -> Row:
    name = opt["name"]
    match = cid or opt.get("course_id")
    basis = "Выбранный курс"
    if not match:
        possible = rows(
            db,
            """SELECT DISTINCT r.course_id FROM rules r JOIN courses c ON r.course_id=c.id
            WHERE c.owner=:u AND NOT c.archived AND lower(r.pattern)=ANY(:names)""",
            u=user,
            names=[s.casefold() for s in Path(name).parts] + Path(name).stem.casefold().split(),
        )
        if len(possible) == 1:
            match = possible[0]["course_id"]
            basis = "Правило папки или кода"
        else:
            basis = "Несколько курсов" if possible else "Выберите курс"
    zone = course(db, user, match)["timezone"] if match else "Europe/Moscow"
    date = infer(name, zone)
    if opt.get("day"):
        date.update(
            day=opt["day"],
            clock=opt.get("clock"),
            basis="Задано вручную",
            precision="second" if opt.get("clock") else "date",
        )
    return {**opt, **date, "course_id": match, "rule": basis}


def batch(db: Connection, user: int, bid: int) -> Row:
    record = need(first(db, "SELECT * FROM batches WHERE id=:b AND owner=:u", b=bid, u=user))
    record["items"] = rows(
        db,
        """SELECT i.*,j.id job_id,j.step,j.state job_state,j.error,s.status,j.offset_ms,s.duration_ms
      FROM items i
      LEFT JOIN sources s ON s.id=i.source_id LEFT JOIN jobs j ON s.id=j.source_id
      WHERE i.batch_id=:b ORDER BY i.id""",
        b=bid,
    )
    mark_fallback(db, record["items"])
    return record


def create(db: Connection, user: int, cid: int | None, files: list[Row]) -> Row:
    total = sum(f["size"] for f in files)
    if total > MAX_TOTAL or not 1 <= len(files) <= MAX_ITEMS:
        raise Problem(413, "Превышен лимит партии")
    if shutil.disk_usage(storage).free < total + 512 * MIB:
        raise Problem(507, "Не хватает места на диске", "disk")
    if cid:
        course(db, user, cid)
    bid = first(
        db, "INSERT INTO batches(owner,course_id) VALUES(:u,:c) RETURNING id", u=user, c=cid
    )["id"]
    for file in files:
        p = preview(db, user, cid, file)
        rows(
            db,
            "INSERT INTO items(batch_id,course_id,name,size,options,reason) VALUES(:b,:c,:n,:s,CAST(:o AS jsonb),:r)",
            b=bid,
            c=p["course_id"],
            n=file["name"],
            s=file["size"],
            o=encode(p),
            r=p["rule"],
        )
    return batch(db, user, bid)


def receive(stream: IO[bytes], size: int, target: Path) -> str:
    sha = hashlib.sha256()
    started = time.monotonic()
    with target.open("xb") as f:
        n = 0
        while data := stream.read(MIB):
            n += len(data)
            if n > size:
                raise Problem(413, "Получено больше заявленного")
            if time.monotonic() - started > 1800:
                raise Problem(408, "Превышено время передачи")
            sha.update(data)
            f.write(data)
        if n != size:
            raise Problem(422, "Передача прервана. Повторите выбор файла", "partial")
    return sha.hexdigest()


def link(db: Connection, lid: int, sid: int, part: int = 1) -> None:
    rows(
        db,
        "INSERT INTO lesson_sources VALUES(:l,:s,:p) ON CONFLICT DO NOTHING",
        l=lid,
        s=sid,
        p=part,
    )


def reconcile(db: Connection, cid: int) -> None:
    rows(
        db,
        """DELETE FROM lesson_sources ls USING sources s WHERE ls.source_id=s.id AND s.course_id=:c
              AND s.kind IN ('txt','srt','vtt','pdf') AND NOT s.manual""",
        c=cid,
    )
    rows(
        db,
        """INSERT INTO lesson_sources(lesson_id,source_id)
       SELECT min(ls.lesson_id),d.id FROM sources d JOIN sources v ON v.course_id=d.course_id
         AND lower(regexp_replace(v.name,'[.][^.]+$',''))=lower(regexp_replace(d.name,'[.][^.]+$',''))
       JOIN lesson_sources ls ON ls.source_id=v.id WHERE v.kind='mp4' AND d.course_id=:c
         AND d.kind IN ('txt','srt','vtt','pdf') AND NOT d.manual
       GROUP BY d.id HAVING count(DISTINCT ls.lesson_id)=1 ON CONFLICT DO NOTHING""",
        c=cid,
    )


def organize(db: Connection, cid: int, sid: int, kind: str, opt: Row) -> None:
    if lid := opt.get("lesson_id"):
        need(first(db, "SELECT id FROM lessons WHERE id=:l AND course_id=:c", c=cid, l=lid))
        link(db, lid, sid)
        rows(db, "UPDATE sources SET manual=true WHERE id=:s", s=sid)
    elif kind == "mp4":
        grouping, part = group(opt["name"])
        title = opt.get("title") or "Занятие " + (opt.get("day") or "без даты") + (
            " · " + opt["clock"][:5] if opt.get("clock") else ""
        )
        lid = first(
            db,
            """INSERT INTO lessons(course_id,day,clock,precision,title,topic,basis,grouping)
        VALUES(:c,:d,:t,:p,:n,:topic,:b,:g) ON CONFLICT(course_id,grouping) DO UPDATE SET grouping=excluded.grouping RETURNING id""",
            c=cid,
            d=opt.get("day"),
            t=opt.get("clock"),
            p=opt["precision"],
            n=title,
            topic=opt.get("topic") or "",
            b=opt["basis"],
            g=grouping,
        )["id"]
        link(db, lid, sid, part)
    reconcile(db, cid)


def register(db: Connection, item: Row, path: Path, sha: str, kind: str, rid: str) -> Row:
    cid = item["course_id"]
    opt = item["options"]
    rows(db, "SELECT id FROM courses WHERE id=:c FOR NO KEY UPDATE", c=cid)
    old = first(db, "SELECT id FROM sources WHERE course_id=:c AND sha=:sha", c=cid, sha=sha)
    if old:
        sid = old["id"]
        # Если первым пришёл дубль без даты, более точное имя уточняет ту же карточку.
        if kind == "mp4" and opt.get("day"):
            rows(
                db,
                """UPDATE lessons l SET day=:d,clock=:t,precision=:p,basis='Имя повторной копии',
                title=CASE WHEN title LIKE 'Занятие без даты%' THEN :title ELSE title END
                FROM lesson_sources ls WHERE ls.lesson_id=l.id AND ls.source_id=:s
                AND l.day IS NULL AND NOT l.edited""",
                d=opt["day"],
                t=opt["clock"],
                p=opt["precision"],
                s=sid,
                title="Занятие " + opt["day"],
            )

    else:
        rows(db, "SELECT pg_advisory_xact_lock(4836902)")
        if first(
            db, "SELECT count(*) n FROM jobs WHERE state IN ('queued','running','retry_wait')"
        )["n"] >= int(os.getenv("LM_QUEUE", "1000")):
            raise Problem(429, "Очередь заполнена, повторите позже", "queue")
        if kind == "mp4":
            with path.open("rb") as f:
                if b"ftyp" not in f.read(64):
                    raise Problem(415, "Повреждён заголовок MP4", "format")
        key = uuid4().hex
        sid = first(
            db,
            """INSERT INTO sources(course_id,name,sha,kind,size,file_key,language,chat_id)
          VALUES(:c,:n,:h,:k,:s,:f,:l,:chat) RETURNING id""",
            c=cid,
            n=Path(item["name"]).name,
            h=sha,
            k=kind,
            s=item["size"],
            f=key,
            l=opt.get("language"),
            chat=opt.get("chat_id"),
        )["id"]
        organize(db, cid, sid, kind, opt)
        rows(db, "INSERT INTO jobs(source_id,request_id) VALUES(:s,:req)", s=sid, req=rid)
        path.replace(storage / key)
    return {
        "state": "duplicate" if old else "accepted",
        "source_id": sid,
        "job_id": first(db, "SELECT id FROM jobs WHERE source_id=:s", s=sid)["id"],
    }


def expand(db: Connection, item: Row, path: Path, rid: str) -> Row:
    with ZipFile(path) as z:
        members = [f for f in z.infolist() if not f.is_dir() and not ignored(f.filename)]
        if len(members) > MAX_ITEMS:
            raise Problem(413, "Слишком много файлов в архиве")
        for f in members:
            opt = preview(
                db,
                item["owner"],
                item["course_id"],
                {
                    "name": f.filename,
                    "size": f.file_size,
                    "language": item["options"].get("language"),
                },
            )
            child = first(
                db,
                """INSERT INTO items(batch_id,course_id,name,size,options,parent)
            VALUES(:b,:c,:n,:s,CAST(:o AS jsonb),:p) RETURNING *""",
                b=item["batch_id"],
                c=opt["course_id"],
                n=f.filename,
                s=f.file_size,
                o=encode(opt),
                p=item["id"],
            )
            if Path(f.filename).suffix.lower() == ".zip":
                rows(
                    db,
                    "UPDATE items SET state='failed',reason='Выберите вложенный ZIP отдельно' WHERE id=:i",
                    i=child["id"],
                )
                continue
            with z.open(f) as stream:
                try:
                    with db.begin_nested():
                        accept(db, child, stream, rid)
                except Problem as e:
                    rows(
                        db,
                        "UPDATE items SET state='failed',reason=:r WHERE id=:i",
                        r=e.message,
                        i=child["id"],
                    )
    return {"state": "expanded", "source_id": None}


def accept(db: Connection, item: Row, stream: IO[bytes], rid: str) -> Row:
    size = item["size"]
    kind = limits(item["name"], size)
    path = storage / (uuid4().hex + ".part")
    try:
        sha = receive(stream, size, path)
        if item.get("sha"):
            if sha != item["sha"]:
                raise Problem(409, "Элемент уже содержит другой файл", "conflict")
            return item
        if not item["course_id"]:
            path.replace(storage / f"inbox-{item['id']}")
            result: Row = {"state": "review", "source_id": None}
        else:
            if kind == "zip":
                try:
                    kind = archive(path)
                except ValueError as exc:
                    raise Problem(422, str(exc), "archive") from exc
            result = (
                expand(db, item, path, rid)
                if kind == "zip"
                else register(db, item, path, sha, kind, rid)
            )
        rows(
            db,
            """UPDATE items SET state=:state,sha=:sha,source_id=:s,received=size,
                reason=CASE WHEN state='failed' THEN options->>'rule' ELSE reason END
                WHERE id=:i""",
            state=result["state"],
            sha=sha,
            s=result["source_id"],
            i=item["id"],
        )
        return {**result, "sha": sha}
    finally:
        path.unlink(missing_ok=True)


def upload(user: int, bid: int, iid: int, stream: IO[bytes], rid: str) -> Row:
    if not TRANSFERS.acquire(False):
        raise Problem(429, "Две передачи уже выполняются", "busy")
    try:
        with engine.begin() as db:
            item = need(
                first(
                    db,
                    """SELECT i.*,b.owner FROM items i JOIN batches b ON i.batch_id=b.id
                WHERE b.owner=:u AND b.id=:b AND i.id=:i FOR UPDATE OF i""",
                    u=user,
                    b=bid,
                    i=iid,
                )
            )
            return accept(db, item, stream, rid)
    except Problem as exc:
        with engine.begin() as db:
            rows(
                db,
                "UPDATE items SET state='failed',reason=:r WHERE id=:i AND sha IS NULL AND batch_id IN (SELECT id FROM batches WHERE owner=:u AND id=:b)",
                u=user,
                b=bid,
                i=iid,
                r=exc.message,
            )
        raise
    finally:
        TRANSFERS.release()
