"""Демонстрационные профили создаются только явным включением LM_DEMO."""

from argon2 import PasswordHasher

from .db import demo, engine, rows


def seed() -> None:
    if not demo:
        raise RuntimeError("Установите LM_DEMO=1 только для локального демо")
    with engine.begin() as db:
        for login in ("student", "guest"):
            rows(
                db,
                "INSERT INTO users(login,password_hash) VALUES(:name,:p) ON CONFLICT DO NOTHING",
                name=login,
                p=PasswordHasher().hash(f"{login}-demo"),
            )


if __name__ == "__main__":
    seed()
