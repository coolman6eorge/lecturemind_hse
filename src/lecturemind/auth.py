import os
import secrets
from typing import Annotated

from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError
from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel, Field

from . import openrouter
from .db import Problem, Row, demo, digest, engine, first, rows

router = APIRouter()


class Credentials(BaseModel):
    login: str = Field(max_length=60)
    password: str = Field(max_length=256)


def current(request: Request) -> int:
    with engine.begin() as db:
        item = first(
            db,
            "SELECT owner FROM sessions WHERE token_hash=:t AND expires>now()",
            t=digest(request.cookies.get("lm", "")),
        )
        if not item:
            raise Problem(401, "Войдите в систему", "unauthorized")
        return int(item["owner"])


User = Annotated[int, Depends(current)]


@router.post("/sessions")
def login(data: Credentials, response: Response) -> Row:
    with engine.begin() as db:
        account = first(db, "SELECT * FROM users WHERE login=:l", l=data.login)
        try:
            if not account or not PasswordHasher().verify(account["password_hash"], data.password):
                raise VerifyMismatchError
        except VerifyMismatchError as e:
            raise Problem(401, "Неверный логин или пароль", "unauthorized") from e
        token = secrets.token_urlsafe(32)
        rows(db, "DELETE FROM sessions WHERE expires<=now()")
        rows(
            db,
            "INSERT INTO sessions VALUES(:t,:u,now()+interval '12 hours')",
            t=digest(token),
            u=account["id"],
        )
    response.set_cookie(
        "lm",
        token,
        httponly=True,
        samesite="strict",
        secure=os.getenv("LM_SECURE") == "1",
        max_age=43200,
    )
    return {"login": data.login}


@router.delete("/sessions/current")
def logout(request: Request, response: Response, user: User) -> Row:
    with engine.begin() as db:
        rows(
            db,
            "DELETE FROM sessions WHERE owner=:u AND token_hash=:t",
            u=user,
            t=digest(request.cookies["lm"]),
        )
    response.delete_cookie("lm")
    return {"ok": True}


@router.get("/me")
def me(user: User) -> Row:
    config = openrouter.settings()
    with engine.begin() as db:
        return {
            **first(db, "SELECT id,login FROM users WHERE id=:u", u=user),
            "ai": config.llm_provider != "off",
            "llm_provider": config.llm_provider,
            "llm_model": config.llm_model or None,
            "asr_provider": config.asr_provider,
            "embedding_provider": config.embedding_provider,
            "demo": demo,
        }
