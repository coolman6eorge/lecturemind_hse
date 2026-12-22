"""Доступ к PostgreSQL. Внешняя операция определяет границы транзакции."""

import hashlib
import json
import os
from pathlib import Path
from typing import Any

from sqlalchemy import create_engine, text
from sqlalchemy.engine import Connection

Row = dict[str, Any]
engine = create_engine(
    os.getenv(
        "DATABASE_URL", "postgresql+psycopg://lecturemind:lecturemind@127.0.0.1:55432/lecturemind"
    ),
    pool_pre_ping=True,
    connect_args={"connect_timeout": 4, "options": "-c statement_timeout=30000"},
)
storage = Path(os.getenv("LM_STORAGE", ".local/files")).resolve()
storage.mkdir(parents=True, exist_ok=True)
demo = os.getenv("LM_DEMO", "0") == "1"
ai_on = os.getenv("LM_AI", "0") == "1"


class Problem(Exception):
    def __init__(self, status: int, message: str, code: str = "invalid"):
        self.status = status
        self.message = message
        self.code = code
        super().__init__(message)


def rows(db: Connection, sql: str, **params: Any) -> list[Row]:
    result = db.execute(text(sql), params)
    return [dict(row) for row in result.mappings()] if result.returns_rows else []


def first(db: Connection, sql: str, **params: Any) -> Row:
    return next(iter(rows(db, sql, **params)), {})


def need(record: Row) -> Row:
    if not record:
        raise Problem(404, "Объект не найден", "not_found")
    return record


def course(db: Connection, user: int, cid: int) -> Row:
    return need(first(db, "SELECT * FROM courses WHERE id=:id AND owner=:u", id=cid, u=user))


def source(db: Connection, user: int, sid: int) -> Row:
    return need(
        first(
            db,
            "SELECT s.*,c.timezone FROM sources s JOIN courses c ON c.id=s.course_id WHERE s.id=:id AND c.owner=:u",
            id=sid,
            u=user,
        )
    )


def encode(obj: Any) -> str:
    return json.dumps(obj, ensure_ascii=False, default=str)


def digest(s: str) -> str:
    return hashlib.sha256(s.encode()).hexdigest()
