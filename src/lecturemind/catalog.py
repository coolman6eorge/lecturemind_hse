import hashlib
from datetime import date, time
from typing import Annotated
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import APIRouter, Header, Query, Request, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from . import imports
from .auth import User
from .db import Connection, Problem, Row, course, engine, first, need, rows, source, storage

router = APIRouter()
Limit = Annotated[int, Query(ge=1, le=500)]
Offset = Annotated[int, Query(ge=0)]


class NewCourse(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    semester: str = Field(min_length=1, max_length=80)
    timezone: str = "Europe/Moscow"


class Author(BaseModel):
    chat_id: str = Field(min_length=1, max_length=100)
    author_id: str = Field(min_length=1, max_length=120)


@router.post("/courses", status_code=201)
def add_course(user: User, data: NewCourse) -> Row:
    try:
        ZoneInfo(data.timezone)
    except (ZoneInfoNotFoundError, ValueError) as e:
        raise Problem(422, "Неизвестный часовой пояс") from e
    with engine.begin() as db:
        if first(
            db,
            "SELECT id FROM courses WHERE owner=:u AND name=:n AND semester=:s AND archived",
            u=user,
            n=data.name,
            s=data.semester,
        ):
            raise Problem(
                409, "Такой курс уже есть в архиве. Откройте «Архив курсов» и верните его."
            )
        return first(
            db,
            "INSERT INTO courses(owner,name,semester,timezone) VALUES(:u,:name,:semester,:timezone) RETURNING *",
            u=user,
            **data.model_dump(),
        )


@router.get("/courses")
def courses(
    user: User, limit: Limit = 100, offset: Offset = 0, archived: bool = False
) -> list[Row]:
    with engine.begin() as db:
        return rows(
            db,
            "SELECT * FROM courses WHERE owner=:u AND archived=:a ORDER BY id LIMIT :l OFFSET :o",
            a=archived,
            u=user,
            l=limit,
            o=offset,
        )


@router.get("/courses/{cid}")
def details(user: User, cid: int) -> Row:
    with engine.begin() as db:
        return {
            **course(db, user, cid),
            "trusted": rows(db, "SELECT * FROM trusted_authors WHERE course_id=:c", c=cid),
        }


class ArchiveCourse(BaseModel):
    archived: bool = Field(strict=True)


@router.put("/courses/{cid}/archive", summary="Убрать курс в архив или вернуть его")
def archive_course(user: User, cid: int, data: ArchiveCourse) -> Row:
    """Изменяет видимость курса у владельца, сохраняя файлы и очередь обработки."""
    with engine.begin() as db:
        return need(
            first(
                db,
                "UPDATE courses SET archived=:a WHERE id=:c AND owner=:u RETURNING *",
                a=data.archived,
                c=cid,
                u=user,
            )
        )


@router.put("/courses/{cid}/trusted-authors")
def trust(user: User, cid: int, data: Author) -> Row:
    with engine.begin() as db:
        course(db, user, cid)
        rows(
            db,
            "DELETE FROM trusted_authors WHERE course_id=:c AND chat_id=:chat_id",
            c=cid,
            chat_id=data.chat_id,
        )
        rows(
            db,
            "INSERT INTO trusted_authors VALUES(:c,:chat_id,:author_id)",
            c=cid,
            **data.model_dump(),
        )
        return data.model_dump()


class Item(BaseModel):
    name: str = Field(min_length=1, max_length=512)
    size: int = Field(gt=0)
    course_id: int | None = None
    lesson_id: int | None = None
    day: date | None = None
    clock: time | None = None
    title: str | None = Field(default=None, max_length=180)
    topic: str | None = Field(default=None, max_length=150)
    language: str | None = Field(default=None, pattern="^([a-z]{2}|auto)$")
    chat_id: str | None = Field(default=None, max_length=100)


class Batch(BaseModel):
    course_id: int | None = None
    items: list[Item] = Field(min_length=1, max_length=100)


@router.post("/imports/preview")
def preview(user: User, data: Batch) -> list[Row]:
    with engine.begin() as db:
        return [
            imports.preview(db, user, data.course_id, f.model_dump(mode="json")) for f in data.items
        ]


@router.post("/imports", status_code=201)
def create(user: User, data: Batch) -> Row:
    with engine.begin() as db:
        return imports.create(
            db, user, data.course_id, [f.model_dump(mode="json") for f in data.items]
        )


@router.get("/imports/{bid}")
def get_import(user: User, bid: int) -> Row:
    with engine.begin() as db:
        return imports.batch(db, user, bid)


@router.get("/imports")
def list_imports(user: User, limit: Limit = 10, offset: Offset = 0) -> list[Row]:
    with engine.begin() as db:
        return [
            imports.batch(db, user, b["id"])
            for b in rows(
                db,
                """SELECT b.id FROM batches b LEFT JOIN courses c ON c.id=b.course_id
                WHERE b.owner=:u AND c.archived IS NOT TRUE
                ORDER BY b.id DESC LIMIT :l OFFSET :o""",
                u=user,
                l=limit,
                o=offset,
            )
        ]


@router.put("/imports/{bid}/items/{iid}", status_code=202)
def send(user: User, bid: int, iid: int, file: UploadFile, request: Request) -> Row:
    return imports.upload(user, bid, iid, file.file, request.state.rid)


@router.post("/imports/{bid}/complete")
def complete(user: User, bid: int) -> Row:
    with engine.begin() as db:
        rows(db, "UPDATE batches SET completed=true WHERE id=:b AND owner=:u", b=bid, u=user)
        return imports.batch(db, user, bid)


@router.post("/courses/{cid}/sources", status_code=202)
def single(
    user: User,
    cid: int,
    file: UploadFile,
    request: Request,
    language: str | None = None,
    chat_id: str | None = None,
    idempotency_key: Annotated[str | None, Header(max_length=128)] = None,
) -> Row:
    data = Item(
        name=file.filename or "unknown", size=file.size or 1, language=language, chat_id=chat_id
    )
    with engine.begin() as db:
        b = imports.create(db, user, cid, [data.model_dump()])
        item = b["items"][0]
        if idempotency_key:
            rows(db, "SELECT id FROM courses WHERE id=:c FOR NO KEY UPDATE", c=cid)
            previous = first(
                db,
                "SELECT payload FROM uploads WHERE course_id=:c AND key=:k",
                c=cid,
                k=idempotency_key,
            )
            if previous:
                h = hashlib.sha256()
                for block in iter(lambda: file.file.read(1024**2), b""):
                    h.update(block)
                checksum = h.hexdigest()
                file.file.seek(0)
                if previous["payload"] != checksum + str(language) + str(chat_id):
                    raise Problem(409, "Ключ уже использован для другого содержимого", "conflict")
        result = imports.accept(db, {**item, "owner": user}, file.file, request.state.rid)
        if idempotency_key:
            payload = result["sha"] + str(language) + str(chat_id)
            r = first(
                db,
                """INSERT INTO uploads VALUES(:c,:k,:p,:s)
                ON CONFLICT(course_id,key) DO UPDATE SET key=excluded.key RETURNING payload""",
                c=cid,
                k=idempotency_key,
                p=payload,
                s=result["source_id"],
            )
            if r["payload"] != payload:
                raise Problem(409, "Ключ уже использован для другого содержимого", "conflict")
        return {
            **result,
            "batch_id": b["id"],
            "url": "/api/v1/jobs/" + str(result["job_id"])
            if "job_id" in result
            else "/api/v1/imports/" + str(b["id"]),
        }


SOURCE_SQL = """SELECT s.id,s.kind,s.name,s.status,s.size,s.created,s.language,s.duration_ms,j.id job_id,j.step,j.state,j.error,j.offset_ms,
ARRAY(SELECT lesson_id FROM lesson_sources WHERE source_id=s.id) lesson_ids FROM sources s JOIN jobs j ON s.id=j.source_id"""


@router.get("/courses/{cid}/sources")
def sources(user: User, cid: int, limit: Limit = 200, offset: Offset = 0) -> list[Row]:
    with engine.begin() as db:
        course(db, user, cid)
        result = rows(
            db,
            SOURCE_SQL + " WHERE s.course_id=:c ORDER BY s.id DESC LIMIT :l OFFSET :o",
            c=cid,
            l=limit,
            o=offset,
        )
        imports.mark_fallback(db, result)
        return result


@router.get("/sources/{sid}/content")
def content(user: User, sid: int) -> FileResponse:
    with engine.begin() as db:
        s = source(db, user, sid)
        mime = {"pdf": "application/pdf", "mp4": "video/mp4"}.get(
            s["kind"], "application/octet-stream"
        )
        return FileResponse(
            storage / s["file_key"],
            media_type=mime,
            filename=s["name"],
            content_disposition_type="inline" if s["kind"] in {"mp4", "pdf"} else "attachment",
        )


@router.get("/sources/{sid}/fragments")
def fragments(user: User, sid: int, limit: Limit = 200, offset: Offset = 0) -> list[Row]:
    with engine.begin() as db:
        source(db, user, sid)
        return rows(
            db,
            "SELECT id,source_id,seq,text,locator,current FROM fragments WHERE source_id=:s ORDER BY seq LIMIT :l OFFSET :o",
            s=sid,
            l=limit,
            o=offset,
        )


@router.get("/fragments/{fid}/context")
def context(user: User, fid: int) -> Row:
    with engine.begin() as db:
        f = need(
            first(
                db, "SELECT id,source_id,seq,text,locator,current FROM fragments WHERE id=:f", f=fid
            )
        )
        s = source(db, user, f["source_id"])
        nearby = rows(
            db,
            "SELECT id,text,locator FROM fragments WHERE source_id=:s AND ABS(seq-:n)<=2 ORDER BY seq",
            s=s["id"],
            n=f["seq"],
        )
        return {**f, "name": s["name"], "kind": s["kind"], "nearby": nearby}


def job(db: Connection, user: int, jid: int) -> Row:
    result = need(
        first(
            db,
            """SELECT j.id,j.source_id,j.state,j.step,j.attempts,j.offset_ms,j.error,j.created,j.finished,j.request_id
    FROM jobs j JOIN sources s ON s.id=j.source_id JOIN courses c ON c.id=s.course_id WHERE j.id=:j AND c.owner=:u""",
            j=jid,
            u=user,
        )
    )
    imports.mark_fallback(db, [result], key="id")
    return result


@router.get("/jobs/{jid}")
def get_job(user: User, jid: int) -> Row:
    with engine.begin() as db:
        return job(db, user, jid)


@router.get("/courses/{cid}/lessons")
def lessons(user: User, cid: int, limit: Limit = 200, offset: Offset = 0) -> list[Row]:
    with engine.begin() as db:
        course(db, user, cid)
        return rows(
            db,
            """SELECT l.*,ARRAY(SELECT source_id FROM lesson_sources WHERE lesson_id=l.id ORDER BY part) source_ids
          FROM lessons l WHERE course_id=:c ORDER BY day NULLS LAST,clock NULLS LAST,id LIMIT :n OFFSET :off""",
            c=cid,
            n=limit,
            off=offset,
        )


def facts(db: Connection, cid: int, aid: int | None = None) -> list[Row]:
    result = rows(
        db,
        "SELECT * FROM assignments WHERE course_id=:c AND (:a=0 OR id=:a) ORDER BY title",
        c=cid,
        a=aid or 0,
    )
    for a in result:
        claims = rows(db, "SELECT * FROM claims WHERE assignment_id=:a ORDER BY id", a=a["id"])
        for claim in claims:
            claim["evidence"] = rows(
                db,
                """SELECT e.fragment_id,e.quote,f.locator,f.source_id,s.name,f.current,
              (ta.author_id IS NOT NULL AND COALESCE(f.locator->>'forwarded','false')='false') trusted
              FROM evidence e JOIN fragments f ON f.id=e.fragment_id JOIN sources s ON s.id=f.source_id
              LEFT JOIN trusted_authors ta ON ta.course_id=s.course_id AND ta.chat_id=f.locator->>'chat_id' AND ta.author_id=f.locator->>'author_id'
              WHERE e.claim_id=:id ORDER BY f.current DESC,f.id""",
                id=claim["id"],
            )
        a["claims"] = claims
        a["deadline"] = next(
            (
                cl["value"]
                for cl in claims
                if cl["attribute"] == "deadline" and cl["state"] == "confirmed"
            ),
            None,
        )
    return result


@router.get("/courses/{cid}/assignments")
def assignments(user: User, cid: int) -> list[Row]:
    with engine.begin() as db:
        course(db, user, cid)
        return facts(db, cid)
