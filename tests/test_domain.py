"""US-002/005/006/007. Срок и канал устанавливаются для конкретного события."""

import json
from pathlib import Path

import pytest

from lecturemind.domain import extract
from lecturemind.ingestion import parse

ROOT = Path(__file__).parent / "fixtures"
PUB = {"published": "2026-12-09T22:30:00+03:00"}


def test_zip_to_claims() -> None:
    expected = json.loads((ROOT / "expected.json").read_text())["cases"][0]
    messages = parse(ROOT / "samples" / expected["file"], "telegram", "Europe/Moscow")
    facts = {m["locator"]["message_id"]: extract(**m) for m in messages}
    assert {f["title"]: f["value"] for f in facts[101]} == expected["dates"]
    assert all(f["quote"] in messages[0]["text"] and f["title"] in f["quote"] for f in facts[101])
    assert ("requirement", "Ссылка на репозиторий") in {
        (x["attribute"], x["value"]) for x in facts[102]
    }
    assert not facts[103]
    assert {x["attribute"]: x["value"] for x in facts[104]} == {
        "channel": "Личные сообщения",
        "deadline": None,
    }
    assert not any(facts[mid] for mid in [105, 106, 107])


@pytest.mark.parametrize(
    ("title", "value", "expected", "precision"),
    [
        ("Четвёртая контрольная точка", "вчера", "2026-12-08", "date"),
        ("КТ 4", "завтра в 19:30", "2026-12-10T19:30", "minute"),
        ("КТ-4", "сегодня до 23:59", "2026-12-09T23:59", "minute"),
        ("Контрольная точка №4", "14 декабря", "2026-12-14", "date"),
        ("КТ‑4", "через 10 дней", "2026-12-19", "date"),
        ("КТ4", "01/11/26", "2026-11-01", "date"),
        ("КТ 4", "2026-11-27", "2026-11-27", "date"),
        ("КТ 4", "2 января", None, "unknown"),
        ("КТ-4", "послезавтра", "2026-12-11", "date"),
        ("КТ 4", "29 февраля 2028", "2028-02-29", "date"),
        ("КТ 4", "31 апреля 2026", None, "unknown"),
        ("КТ 4", "15.12.2026 в 25:00", None, "unknown"),
        ("КТ 4", "12.11 или 17.11", None, "unknown"),
        ("КТ 4", "переносится с 15.11.2026", None, "unknown"),
        ("КТ 4", "переносится с 15.11.2026 на 16.11.2026", "2026-11-16", "date"),
        ("КТ 4", "срок уточняется", None, "unknown"),
    ],
)
def test_local_time(title: str, value: str, expected: str | None, precision: str) -> None:
    msg = f"{title} — {value}"
    candidate = extract(msg, PUB)[0]
    assert candidate["title"] == "КТ-4"
    assert candidate["value"] == expected
    assert candidate["precision"] == precision
    assert candidate["reason"] and candidate["quote"] == msg


@pytest.mark.parametrize("locator", [{}, {"published": "?"}])
def test_relative_requires_anchor(locator: dict[str, str]) -> None:
    assert extract("Сдайте доклад завтра", locator)[0]["value"] is None


def test_independent_tasks() -> None:
    text = "Сдать лабораторную работу №3 в PDF до 24.12.2026 через Telegram. Доклад до 10.11.2026; Сдать макет до 11.11.2026"
    assert [(e["title"], e["attribute"], e["value"]) for e in extract(text, PUB)] == [
        ("Лабораторная работа 3", "deadline", "2026-12-24"),
        ("Лабораторная работа 3", "channel", "Telegram"),
        ("Лабораторная работа 3", "format", "PDF"),
        ("Доклад", "deadline", "2026-11-10"),
        ("Макет", "deadline", "2026-11-11"),
    ]


def test_non_evidence() -> None:
    for text in [
        "КП 4 14.11.2026",
        "Я думаю, КТ-4 завтра",
        "Когда сдавать видео?",
        "Смотрели видео",
        "КТ-4 обсуждается",
    ]:
        assert not extract(text, PUB)
