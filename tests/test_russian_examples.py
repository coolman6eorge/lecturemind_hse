"""Проверка содержимого файлов для ручной загрузки без БД и весов моделей."""

import json
import subprocess
from pathlib import Path
from unicodedata import normalize

import pytest

from lecturemind import domain, ingestion, schedule

ROOT = Path(__file__).resolve().parents[1] / "examples" / "ru"
ZONE = "Europe/Moscow"


def folder(name: str) -> Path:
    return next(p for p in ROOT.iterdir() if normalize("NFC", p.name) == name)


@pytest.mark.parametrize(
    "name,author,extra,deadlines,answers",
    [
        (
            "Алгоритмы",
            "user81",
            "Лабораторная работа 1",
            ("2026-12-24T18:00", "2026-12-27", "2026-12-27T20:00", "2027-01-11T10:00"),
            ("таблицу шагов двоичного поиска", "журнал перестановок и итоговый порядок заявок"),
        ),
        (
            "Базы данных",
            "user82",
            "Лабораторная работа 2",
            ("2026-12-25T17:00", "2026-12-28", "2026-12-30T19:00", "2027-01-13T12:00"),
            ("схему таблиц с первичными и внешними ключами", "запрос и таблицу просроченных выдач"),
        ),
        (
            "Дизайн интерфейсов",
            "user83",
            "Макет",
            ("2026-12-24T16:00", "2026-12-26", "2026-12-29T18:00", "2027-01-15T11:00"),
            (
                "карту действий читателя и два эскиза формы",
                "прототип и три наблюдения за пользователем",
            ),
        ),
    ],
)
def test_assignment_sources(
    name: str, author: str, extra: str, deadlines: tuple[str, ...], answers: tuple[str, str]
) -> None:
    course = folder(name)
    chat = course / "01 Объявления.zip"
    assert ingestion.archive(chat) == "telegram"
    messages = ingestion.parse(chat, "telegram", ZONE)
    facts = [
        (fragment["locator"], fact)
        for fragment in messages
        for fact in domain.extract(fragment["text"], fragment["locator"])
    ]
    assert {loc["author_id"] for loc, _ in facts} == {author}
    assert [
        (fact["title"], fact["value"], fact["precision"])
        for _, fact in facts
        if fact["attribute"] == "deadline"
    ] == [
        ("КТ-1", deadlines[0], "minute"),
        (extra, deadlines[1], "date"),
        ("КТ-2", deadlines[2], "minute"),
        ("Экзамен", deadlines[3], "minute"),
    ]
    assert [
        (loc["reply_to"], fact["title"], fact["value"])
        for loc, fact in facts
        if fact["attribute"] == "channel"
    ] == [(3, "КТ-1", "Личные сообщения")]
    pages = ingestion.parse(course / "02 Практикум.pdf", "pdf", ZONE)
    for number, (page, answer) in enumerate(zip(pages, answers, strict=True), 1):
        assert page["locator"]["page"] == number
        subject = domain.subject(f"Что требуется для КТ-{number}?")
        (requirement,) = domain.extract(page["text"], page["locator"])
        assert requirement["title"] == subject
        assert requirement["attribute"] == "requirement"
        assert requirement["value"] == f"Для КТ-{number} приложите {answer}."


@pytest.mark.parametrize(
    "name,days,time",
    [
        ("Алгоритмы", ("2026-12-07", "2026-12-14"), "10:00:00"),
        ("Базы данных", ("2026-12-08", "2026-12-15"), "12:00:00"),
        ("Дизайн интерфейсов", ("2026-12-09", "2026-12-16"), "16:00:00"),
    ],
)
def test_lesson_files(name: str, days: tuple[str, str], time: str) -> None:
    course = folder(name)
    files = [p for p in course.iterdir() if not ingestion.ignored(p.name)]
    assert sorted(p.suffix for p in files) == [".mp4", ".mp4", ".pdf", ".txt", ".zip"]
    videos = sorted(course.glob("*.mp4"), key=lambda p: schedule.infer(p.name)["day"])
    for video, day in zip(videos, days, strict=True):
        stamp = schedule.infer(video.name, ZONE)
        assert (stamp["day"], stamp["clock"]) == (day, time)
        probe = subprocess.check_output(
            [
                "ffprobe",
                "-v",
                "error",
                "-show_entries",
                "stream=codec_type,codec_name:stream_tags=language:format=duration",
                "-of",
                "json",
                str(video),
            ]
        )
        metadata = json.loads(probe)
        streams = {s["codec_type"]: s for s in metadata["streams"]}
        assert 5 < float(metadata["format"]["duration"]) < 30
        assert streams["video"]["codec_name"] == "h264"
        assert streams["audio"]["codec_name"] == "aac"
        assert streams["audio"]["tags"]["language"] == "rus"
    note = videos[1].with_suffix(".txt")
    fragments = ingestion.parse(note, "txt", ZONE)
    assert fragments
    for fragment in fragments:
        assert not domain.extract(fragment["text"], fragment["locator"])


def test_deadline_update_keeps_original_chat() -> None:
    old = ingestion.parse(folder("Алгоритмы") / "01 Объявления.zip", "telegram", ZONE)
    update = folder("Перенос") / "Алгоритмы - перенос КТ-1.zip"
    assert ingestion.archive(update) == "telegram"
    new = ingestion.parse(update, "telegram", ZONE)
    assert new[:-1] == old
    loc = new[-1]["locator"]
    assert loc["message_id"] == 8
    assert loc["reply_to"] == old[1]["locator"]["message_id"]
    for key in ("chat_id", "author_id"):
        assert loc[key] == old[1]["locator"][key]
    (moved,) = domain.extract(new[-1]["text"], loc)
    assert (moved["title"], moved["attribute"], moved["value"]) == (
        "КТ-1",
        "deadline",
        "2026-12-26T18:00",
    )
    assert "Перенос" in moved["reason"]
