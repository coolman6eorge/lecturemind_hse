"""US-008…011. Управление сохранёнными материалами и ручное распределение."""

from datetime import date, time
from typing import Literal

from fastapi import APIRouter, Request
from pydantic import BaseModel, Field

from . import openrouter
from .auth import User
from .catalog import SOURCE_SQL, job
from .db import Connection, Problem, Row, course, encode, engine, first, need, rows, source, storage
from .imports import accept, link, mark_fallback, organize, preview, reconcile
from .worker import refresh

router = APIRouter()


class ChangeLesson(BaseModel):
    day: date | None = None
    clock: time | None = None
    title: str | None = Field(default=None, min_length=1, max_length=180)
    topic: str | None = Field(default=None, max_length=180)


class Links(BaseModel):
    course_id: int | None = None
    lesson_ids: list[int] = Field(max_length=100)


class Destination(BaseModel):
    course_id: int


class Rule(Destination):
    pattern: str = Field(min_length=1, max_length=160)


@router.get("/rules")
def rules(user: User) -> list[Row]:
    with engine.begin() as db:
        return rows(
            db,
            "SELECT r.* FROM rules r JOIN courses c ON c.id=r.course_id WHERE c.owner=:u AND NOT c.archived ORDER BY r.id",
            u=user,
        )


@router.post("/rules")
def rule(user: User, data: Rule) -> Row:
    with engine.begin() as db:
        course(db, user, data.course_id)
        return first(
            db,
            "INSERT INTO rules(course_id,pattern) VALUES(:c,:p) RETURNING *",
            c=data.course_id,
            p=data.pattern.casefold().strip(),
        )


@router.delete("/rules/{rid}")
def remove_rule(user: User, rid: int) -> Row:
    with engine.begin() as db:
        return need(
            first(
                db,
                "DELETE FROM rules USING courses c WHERE rules.course_id=c.id AND c.owner=:u AND rules.id=:r RETURNING rules.id",
                u=user,
                r=rid,
            )
        )


@router.post("/imports/{bid}/items/{iid}/assign")
def assign(user: User, bid: int, iid: int, data: Destination, request: Request) -> Row:
    with engine.begin() as db:
        course(db, user, data.course_id)
        item = need(
            first(
                db,
                """SELECT i.*,b.owner FROM items i JOIN batches b ON i.batch_id=b.id
        WHERE i.id=:i AND b.id=:b AND b.owner=:u AND i.state='review' FOR UPDATE OF i""",
                i=iid,
                b=bid,
                u=user,
            )
        )
        opt = preview(db, user, data.course_id, item["options"])
        rows(
            db,
            "UPDATE items SET course_id=:c,options=CAST(:o AS jsonb) WHERE id=:i",
            c=data.course_id,
            o=encode(opt),
            i=iid,
        )
        path = storage / f"inbox-{iid}"
        with path.open("rb") as f:
            result = accept(
                db,
                {**item, "course_id": data.course_id, "options": opt, "sha": None},
                f,
                request.state.rid,
            )
    path.unlink(missing_ok=True)
    return result


def lesson(db: Connection, user: int, lid: int) -> Row:
    return need(
        first(
            db,
            "SELECT l.* FROM lessons l JOIN courses c ON l.course_id=c.id WHERE l.id=:l AND c.owner=:u",
            l=lid,
            u=user,
        )
    )


@router.get("/lessons/{lid}")
def detail(user: User, lid: int) -> Row:
    with engine.begin() as db:
        info = lesson(db, user, lid)
        src = rows(
            db,
            SOURCE_SQL
            + " JOIN lesson_sources ls ON s.id=ls.source_id WHERE ls.lesson_id=:l ORDER BY ls.part,s.id",
            l=lid,
        )
        mark_fallback(db, src)
        summary = rows(
            db,
            """WITH available AS (
                SELECT f.id fragment_id, f.text quote, f.locator, f.source_id, ls.part, f.seq,
                       (f.locator->>'summary_rank')::int AS priority
                FROM fragments f JOIN sources s ON f.source_id=s.id
                JOIN lesson_sources ls ON ls.source_id=s.id
                WHERE ls.lesson_id=:l AND f.current AND s.status='ready'
               ), chosen AS (
                SELECT * FROM available
                WHERE priority IS NOT NULL OR NOT EXISTS(SELECT 1 FROM available WHERE priority IS NOT NULL)
                ORDER BY priority NULLS LAST,part,seq,fragment_id LIMIT 6
               )
               SELECT fragment_id,quote,locator,source_id FROM chosen ORDER BY part,seq,fragment_id""",
            l=lid,
        )
        return {**info, "sources": src, "summary": summary}


@router.patch("/lessons/{lid}")
def edit(user: User, lid: int, data: ChangeLesson) -> Row:
    with engine.begin() as db:
        old = lesson(db, user, lid)
        new = {**old, **data.model_dump(exclude_unset=True)}
        if new["clock"] and not new["day"]:
            raise Problem(422, "Укажите дату для времени")
        rows(
            db,
            "INSERT INTO decisions(owner,lesson_id,action,details) VALUES(:u,:l,'edit',CAST(:v AS jsonb))",
            u=user,
            l=lid,
            v=encode({"old": old, "value": new}),
        )
        return first(
            db,
            """UPDATE lessons SET day=:d,clock=:t,topic=:p,title=:n,precision=:prec,
        edited=true,basis='Ручная правка' WHERE id=:l RETURNING *""",
            l=lid,
            d=new["day"],
            t=new["clock"],
            n=new["title"] or old["title"],
            p=new["topic"] or "",
            prec="second" if new["clock"] else "date" if new["day"] else "unknown",
        )


def clean(db: Connection, cid: int) -> None:
    rows(
        db,
        "DELETE FROM lessons l WHERE l.course_id=:c AND NOT EXISTS(SELECT 1 FROM lesson_sources WHERE lesson_id=l.id)",
        c=cid,
    )
    rows(
        db,
        "DELETE FROM claims cl USING assignments a WHERE cl.assignment_id=a.id AND a.course_id=:c AND NOT EXISTS(SELECT 1 FROM evidence WHERE claim_id=cl.id)",
        c=cid,
    )
    rows(
        db,
        "DELETE FROM assignments a WHERE course_id=:c AND NOT EXISTS(SELECT 1 FROM claims WHERE assignment_id=a.id)",
        c=cid,
    )
    rows(
        db,
        "DELETE FROM revisions r WHERE course_id=:c AND NOT EXISTS(SELECT 1 FROM origins WHERE revision_id=r.id)",
        c=cid,
    )
    refresh(db, cid)
    reconcile(db, cid)


def forget(db: Connection, cid: int, sid: int) -> None:
    rows(
        db,
        """DELETE FROM turns t USING conversations v WHERE v.course_id=:c AND v.id=t.conversation_id AND
    EXISTS (SELECT 1 FROM jsonb_array_elements(t.response->'claims') cl,
    jsonb_array_elements(cl->'citations') ev WHERE ev->>'source_id'=:s)""",
        c=cid,
        s=str(sid),
    )
    rows(db, "DELETE FROM uploads WHERE source_id=:s", s=sid)


def relocate(db: Connection, user: int, s: Row, cid: int) -> None:
    sid = s["id"]
    course(db, user, cid)
    if s["status"] not in ("ready", "NO_SPEECH") or s["job_state"] in (
        "queued",
        "running",
        "retry_wait",
    ):
        raise Problem(409, "Дождитесь обработки перед переносом")
    forget(db, s["course_id"], sid)
    rows(
        db,
        "DELETE FROM evidence USING fragments f WHERE evidence.fragment_id=f.id AND f.source_id=:s",
        s=sid,
    )
    rows(db, "UPDATE sources SET course_id=:c,status='queued' WHERE id=:s", s=sid, c=cid)
    rows(db, "UPDATE items SET course_id=:c WHERE source_id=:s", c=cid, s=sid)
    phase = "extract"
    if s["kind"] == "telegram":
        rows(db, "DELETE FROM fragments WHERE source_id=:s", s=sid)
        phase = "parse"
    rows(
        db,
        "UPDATE jobs SET state='queued',step=:p,attempts=0,finished=NULL WHERE source_id=:s",
        s=sid,
        p=phase,
    )


@router.put("/sources/{sid}/links")
def links(user: User, sid: int, data: Links) -> Row:
    with engine.begin() as db:
        # При повторном анализе материал остаётся доступен, но переносить его пока нельзя.
        s = need(
            first(
                db,
                """SELECT s.*,j.state AS job_state FROM jobs j JOIN sources s ON s.id=j.source_id
                JOIN courses c ON c.id=s.course_id WHERE s.id=:s AND c.owner=:u FOR UPDATE OF j,s""",
                s=sid,
                u=user,
            )
        )
        cid = data.course_id or s["course_id"]
        for lid in data.lesson_ids:
            if lesson(db, user, lid)["course_id"] != cid:
                raise Problem(404, "Занятие не найдено")
        rows(db, "DELETE FROM lesson_sources WHERE source_id=:s", s=sid)
        if cid != s["course_id"]:
            relocate(db, user, s, cid)
        rows(db, "UPDATE sources SET manual=true WHERE id=:s", s=sid)
        for lid in data.lesson_ids:
            link(db, lid, sid)
            rows(
                db,
                "INSERT INTO decisions(owner,lesson_id,action,details) VALUES(:u,:l,'link',CAST(:v AS jsonb))",
                u=user,
                l=lid,
                v=encode({"source_id": sid}),
            )
        if not data.lesson_ids and s["kind"] == "mp4":
            opt = preview(db, user, cid, {"name": s["name"]})
            organize(db, cid, sid, "mp4", {**opt, "name": "separate.mp4"})
        clean(db, s["course_id"])
        reconcile(db, cid)
        return {"source_id": sid, "course_id": cid}


@router.delete("/sources/{sid}")
def delete(user: User, sid: int) -> Row:
    with engine.begin() as db:
        s = source(db, user, sid)
        cid = s["course_id"]
        rows(db, "SELECT id FROM jobs WHERE source_id=:s FOR UPDATE", s=sid)
        rows(db, "SELECT id FROM courses WHERE id=:c FOR NO KEY UPDATE", c=cid)
        forget(db, cid, sid)
        rows(
            db,
            "UPDATE items SET name='Источник удалён',state='deleted',sha=NULL,options='{}' WHERE source_id=:s",
            s=sid,
        )
        rows(db, "DELETE FROM sources WHERE id=:s", s=sid)
        clean(db, cid)
    (storage / s["file_key"]).unlink(missing_ok=True)
    return {"deleted": sid}


@router.post("/jobs/{jid}/{action}")
def manage(user: User, jid: int, action: Literal["cancel", "retry"]) -> Row:
    with engine.begin() as db:
        j = job(db, user, jid)
        if action == "cancel":
            updated = first(
                db,
                "UPDATE jobs SET state='cancelled',token=NULL WHERE id=:j AND state IN ('queued','running','retry_wait') RETURNING *",
                j=jid,
            )
        else:
            updated = first(
                db,
                """UPDATE jobs j SET state='queued',available=now(),attempts=0,error=NULL,finished=NULL,
                step=CASE WHEN j.state='succeeded' THEN 'extract' ELSE j.step END
                FROM sources s WHERE j.id=:j AND j.source_id=s.id AND (
                    j.state IN ('failed','cancelled') OR
                    (:reanalyze AND j.state='succeeded' AND s.status='ready' AND j.error=:warning)
                ) RETURNING j.state""",
                j=jid,
                reanalyze=openrouter.settings().remote and j["analysis_fallback"],
                warning=j["error"],
            )
        if not updated:
            raise Problem(409, "Действие недоступно для текущего состояния")
        rows(
            db,
            "UPDATE sources SET status=:st WHERE id=:s AND status<>'ready'",
            st=updated["state"],
            s=j["source_id"],
        )
        return job(db, user, jid)
