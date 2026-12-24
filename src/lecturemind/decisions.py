"""US-005/006. Все изменения актуального факта проходят через блокировку задания."""

from datetime import date, datetime
from typing import Literal

from fastapi import APIRouter
from pydantic import BaseModel, Field

from .auth import User
from .catalog import facts
from .db import Connection, Problem, Row, course, encode, engine, first, need, rows

router = APIRouter()


class Decision(BaseModel):
    version: int = Field(gt=0)
    action: Literal["confirm", "reject", "correct"]
    reason: str = Field(default="", max_length=500)
    value: str | None = Field(default=None, max_length=500)


class Progress(BaseModel):
    progress: Literal["open", "in_progress", "submitted", "revision", "accepted"]


def own(db: Connection, user: int, aid: int) -> Row:
    return need(
        first(
            db,
            """SELECT a.* FROM assignments a JOIN courses c ON c.id=a.course_id
    WHERE a.id=:a AND c.owner=:u FOR UPDATE OF a""",
            a=aid,
            u=user,
        )
    )


def corrected(value: str, attr: str) -> str:
    if attr != "deadline":
        return "text"
    try:
        if len(value) == 10:
            date.fromisoformat(value)
            return "date"
        datetime.strptime(value, "%Y-%m-%dT%H:%M")
        return "minute"
    except ValueError as exc:
        raise Problem(422, "Укажите корректную дату", "date") from exc


def change(db: Connection, record: Row, data: Decision) -> Row:
    if not data.value or not data.reason.strip():
        raise Problem(422, "Укажите значение и обоснование")
    precision = corrected(data.value, record["attribute"])
    new = first(
        db,
        """INSERT INTO claims(assignment_id,attribute,value,precision,reason)
    VALUES(:a,:attr,:v,:p,'Исправлено вручную') ON CONFLICT(assignment_id,attribute,value)
    DO UPDATE SET precision=excluded.precision RETURNING *""",
        a=record["assignment_id"],
        attr=record["attribute"],
        v=data.value,
        p=precision,
    )
    rows(
        db,
        "INSERT INTO evidence SELECT :n,fragment_id,quote FROM evidence WHERE claim_id=:i ON CONFLICT DO NOTHING",
        n=new["id"],
        i=record["id"],
    )
    if record["id"] != new["id"]:
        rows(db, "UPDATE claims SET state='superseded' WHERE id=:i", i=record["id"])
    return new


@router.post("/claims/{key}/decisions")
@router.post("/conflicts/{key}/resolve")
def decide(user: User, key: int, data: Decision) -> Row:
    with engine.begin() as db:
        target = need(first(db, "SELECT assignment_id FROM claims WHERE id=:id", id=key))
        aid = target["assignment_id"]
        a = own(db, user, aid)
        if a["version"] != data.version:
            raise Problem(409, "Задание изменилось. Обновите карточку", "stale")
        record = need(first(db, "SELECT * FROM claims WHERE id=:i", i=key))
        if record["state"] != "pending":
            raise Problem(409, "Решение уже сохранено", "stale")
        if data.action == "correct":
            record = change(db, record, data)
        previous = first(
            db,
            "SELECT value FROM claims WHERE assignment_id=:a AND attribute=:attr AND state='confirmed'",
            a=aid,
            attr=record["attribute"],
        )
        if record["attribute"] == "deadline" and data.action != "reject":
            if not record["value"]:
                raise Problem(422, "У срока нет даты. Исправьте его с обоснованием")
            rows(
                db,
                "UPDATE claims SET state='superseded' WHERE assignment_id=:a AND attribute='deadline' AND state='confirmed'",
                a=aid,
            )
        state = "rejected" if data.action == "reject" else "confirmed"
        rows(db, "UPDATE claims SET state=:s WHERE id=:i", s=state, i=record["id"])
        rows(db, "UPDATE assignments SET version=version+1 WHERE id=:a", a=aid)
        rows(
            db,
            """INSERT INTO decisions(owner,assignment_id,claim_id,action,reason,version,details)
        VALUES(:u,:a,:i,:act,:r,:v,CAST(:details AS jsonb))""",
            u=user,
            a=aid,
            i=record["id"],
            act=data.action,
            r=data.reason,
            v=data.version,
            details=encode(
                {
                    "old": previous.get("value"),
                    "value": record["value"],
                    "attribute": record["attribute"],
                }
            ),
        )
        return facts(db, a["course_id"], aid)[0]


@router.get("/assignments/{aid}")
def assignment(user: User, aid: int) -> Row:
    with engine.begin() as db:
        return facts(db, own(db, user, aid)["course_id"], aid)[0]


@router.patch("/assignments/{aid}")
def track(user: User, aid: int, data: Progress) -> Row:
    with engine.begin() as db:
        own(db, user, aid)
        return first(
            db, "UPDATE assignments SET progress=:p WHERE id=:i RETURNING *", i=aid, p=data.progress
        )


@router.get("/assignments/{aid}/history")
def history(user: User, aid: int) -> list[Row]:
    with engine.begin() as db:
        own(db, user, aid)
        return rows(db, "SELECT * FROM decisions WHERE assignment_id=:a ORDER BY id", a=aid)


@router.get("/calendar")
def personal_calendar(user: User) -> list[Row]:
    """Подтверждённые сроки по активным предметам текущего владельца."""
    with engine.begin() as db:
        return rows(
            db,
            """SELECT a.id,a.course_id,c.name course_name,a.title,a.progress,a.version,
                      cl.value deadline,cl.precision,'[]'::jsonb claims
               FROM courses c JOIN assignments a ON a.course_id=c.id
               JOIN claims cl ON cl.assignment_id=a.id
               WHERE c.owner=:u AND NOT c.archived AND cl.state='confirmed' AND cl.attribute='deadline'
                 AND cl.value IS NOT NULL ORDER BY cl.value,a.id""",
            u=user,
        )


@router.get("/courses/{cid}/calendar")
def calendar(user: User, cid: int, start: date | None = None, end: date | None = None) -> list[Row]:
    with engine.begin() as db:
        course(db, user, cid)
        return rows(
            db,
            """SELECT a.*,cl.value deadline,cl.precision FROM assignments a JOIN claims cl ON a.id=cl.assignment_id
        WHERE a.course_id=:c AND cl.state='confirmed' AND cl.attribute='deadline' AND
        left(cl.value,10) BETWEEN :lo AND :hi ORDER BY cl.value,a.id""",
            c=cid,
            lo=str(start or date.min),
            hi=str(end or date.max),
        )


@router.get("/courses/{cid}/conflicts")
def conflicts(user: User, cid: int) -> list[Row]:
    with engine.begin() as db:
        course(db, user, cid)
        items = facts(db, cid)
        return [
            {"id": cl["id"], "assignment": a}
            for a in items
            for cl in a["claims"]
            if cl["state"] == "pending"
            and cl["attribute"] == "deadline"
            and cl["value"]
            and any(
                alt["id"] != cl["id"]
                and alt["state"] in ("confirmed", "pending")
                and alt["value"]
                and alt["attribute"] == "deadline"
                for alt in a["claims"]
            )
        ]
