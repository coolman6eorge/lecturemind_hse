"""US-005…007. Извлечение предложений без принятия решений за пользователя."""

import re
from collections.abc import Iterator
from datetime import date, datetime, timedelta
from typing import Any

ORDINALS = ("перв", "втор", "трет", "четв[её]рт", "пят", "шест", "седьм", "восьм", "девят", "десят")
CP = re.compile(
    r"\b(?:к\s*т|контрольн\w*\s+точк\w*)[\s\-‐‑–—№]*(\d{1,2})\b"
    r"|\b(" + "|".join(ORDINALS) + r")\w*\s+контрольн\w*\s+точк\w*\b",
    re.I,
)
EVENTS = [
    (r"видео\w*|ролик\w*|видеозапис\w*", "Видео защиты"),
    (r"доклад\w*", "Доклад"),
    (r"ведомост\w*", "Ведомость"),
    (r"провер(?:к\w*|яю|ит|яем)", "Проверка"),
    (r"макет\w*", "Макет"),
    (r"презентаци\w*", "Презентация"),
    (r"эссе", "Эссе"),
    (r"лабораторн\w*|лаб[ауые]", "Лабораторная работа"),
    (r"реферат\w*", "Реферат"),
    (r"экзамен\w*", "Экзамен"),
    (r"зач[её]т\w*", "Зачёт"),
    (r"отч[её]т\w*", "Отчёт"),
    (r"защит\w*|project review", "Защита проекта"),
    (r"демонстраци\w*|демо", "Демонстрация"),
    (r"проект\w*|репозитори\w*|repository", "Проект"),
    (r"задани\w*|домашк\w*|дз", "Задание"),
]
MONTHS = (
    "январ",
    "феврал",
    "март",
    "апрел",
    "ма[йя]",
    "июн",
    "июл",
    "август",
    "сентябр",
    "октябр",
    "ноябр",
    "декабр",
)
DATE = re.compile(
    r"(?<![\d.])(?:"
    r"(?P<iso>\d{4}-\d\d-\d\d)"
    r"|(?P<relative>завтра|сегодня|вчера|послезавтра|через\s+\d{1,3}\s+(?:день|дня|дней))"
    r"|(?P<day>\d{1,2})(?:[./](?P<month>\d{1,2})(?:[./](?P<year>\d{4}|\d\d))?"
    r"|\s+(?P<name>" + "|".join(MONTHS) + r")[а-я]*(?:\s+(?P<yyyy>\d{4}))?)"
    r")(?!\w)(?:[, ]+?(?:(?:в|до|к)\s+)?(?P<hh>\d{1,2}):(?P<mm>\d\d))?",
    re.I,
)
TRANSFER = re.compile(r"перенос|перен[её]с|перено[шс]|продл|вместо|замен|сдви", re.I)
HEDGE = re.compile(
    r"\b(?:кажется|наверно|вроде|я думаю|по-моему|предполагаю|возможно|наверное|если бы|скорее всего|не уверен)\b",
    re.I,
)
ACTION = re.compile(
    r"\b(?:сда\w*|сдать|дедлайн\w*|срок\w*|отправ\w*|пришл\w*|прис[лы]\w*|"
    r"прикреп\w*|прилож\w*|покаж\w*|запиш\w*|вышл\w*|представ\w*|загруз\w*|"
    r"подготов\w*|закрыва\w*|нужно|требуется|include|show|submit)\b",
    re.I,
)
TEMPORAL = re.compile(r"\b(?:до|по|к|на|не позднее)\b", re.I)
REPOSITORY = re.compile(r"ссыл\w*\s+на\s+репозитори|link to (?:your |the )?repository", re.I)
CHANNELS = [
    (r"личн\w+\s+сообщен\w*|личк\w*|\bлс\b", "Личные сообщения"),
    (r"электронн\w+\s+почт\w*|на почт\w*|e-?mail", "Почта"),
    (r"\b(?:в|через)\s+(телеграм\w*|telegram)\b", "Telegram"),
    (r"\bmoodle\b", "Moodle"),
    (r"\bв\s+чат\w*", "Чат"),
]
FORMATS = [(r"\bpdf\b", "PDF"), (r"\bdocx\b", "DOCX"), (r"\bzip\b", "ZIP"), (r"\bmp4\b", "MP4")]


def _number(cp: re.Match[str]) -> int:
    if cp[1]:
        return int(cp[1])
    return next(i for i, stem in enumerate(ORDINALS, 1) if re.fullmatch(stem, cp[2], re.I))


def _event(text: str) -> str | None:
    for pattern, title in EVENTS:
        if m := re.search(r"\b(?:" + pattern + r")\b", text, re.I):
            if title in {"Лабораторная работа", "Задание"}:
                suffix = re.match(
                    r"(?:\s+работ\w*)?\s*(?:№|#|-)?\s*(\d{1,3})\b(?![./]\d)", text[m.end() :], re.I
                )
                if suffix:
                    return f"{title} {int(suffix[1])}"
            return title
    return None


def _clauses(text: str) -> Iterator[tuple[str, str]]:
    # Разделитель после точки не разрывает 13.11.2026 и не теряет конец фразы.
    for raw in re.split(r"[;\n]+|(?<=[.!?])\s+", text):
        sentence = raw.strip()
        if not sentence or "?" in sentence or HEDGE.search(sentence):
            continue
        parts = list(CP.finditer(sentence))
        if not parts:
            if title := _event(sentence):
                yield title, sentence
            continue
        for i, cp in enumerate(parts):
            start = cp.start() if i else 0
            end = parts[i + 1].start() if i + 1 < len(parts) else len(sentence)
            quote = sentence[start:end].strip(", ")
            yield f"КТ-{_number(cp)}", quote


def _publication(locator: dict[str, Any]) -> date | None:
    if locator.get("published"):
        try:
            return datetime.fromisoformat(str(locator["published"])).date()
        except ValueError:
            return None
    return None


def _relative(value: str, base: date | None) -> tuple[date | None, str]:
    if not base:
        return None, "Для относительного срока нужна дата исходного сообщения"
    offsets = {"вчера": -1, "сегодня": 0, "завтра": 1, "послезавтра": 2}
    days = offsets.get(value.lower())
    if days is None:
        days = int(value.split()[1])
    return base + timedelta(days=days), f"По местной дате сообщения {base.isoformat()}"


def _absolute(m: re.Match[str], base: date | None) -> tuple[date | None, str]:
    if m["iso"]:
        return date.fromisoformat(m["iso"]), "Явная дата"
    if m["month"]:
        month = int(m["month"])
    else:
        month = next(i for i, stem in enumerate(MONTHS, 1) if re.fullmatch(stem, m["name"], re.I))
    year = m["year"] or m["yyyy"]
    if year:
        return date(
            int(year) if len(year) == 4 else 2000 + int(year), month, int(m["day"])
        ), "Явная дата"
    if base and abs(base.month - month) <= 4:
        return date(base.year, month, int(m["day"])), "Год публикации, требуется проверка"
    return None, "Без явного года не определён семестр"


def _due(quote: str, base: date | None) -> tuple[str | None, str, str]:
    matches = list(DATE.finditer(quote))
    if not matches:
        return None, "unknown", "Дата не названа"
    move = TRANSFER.search(quote) is not None
    if len(matches) > 1 and not (move and len(matches) == 2):
        return None, "unknown", "Уточните, какая из дат является сроком"
    m = matches[-1]
    if move and re.search(r"\bс\s*$", quote[: m.start()], re.I):
        return None, "unknown", "Есть прежний срок, новый не указан"
    try:
        dt, reason = _relative(m["relative"], base) if m["relative"] else _absolute(m, base)
        if not dt:
            return None, "unknown", reason
        if move:
            reason = "Перенос. " + reason
        if m["hh"]:
            stamp = datetime(dt.year, dt.month, dt.day, int(m["hh"]), int(m["mm"]))
            return stamp.isoformat(timespec="minutes"), "minute", reason
        return dt.isoformat(), "date", reason
    except (ValueError, OverflowError):
        return None, "unknown", "Проверьте корректность календарной даты и времени"


def _properties(quote: str) -> Iterator[tuple[str, str]]:
    for pattern, value in CHANNELS:
        if re.search(pattern, quote, re.I):
            yield "channel", value
    for pattern, value in FORMATS:
        if re.search(pattern, quote, re.I):
            yield "format", value
    if REPOSITORY.search(quote):
        yield "requirement", "Ссылка на репозиторий"
    if re.search(r"\b(?:прилож\w*|нужно|требуется|покаж\w*|запиш\w*|include|show)\b", quote, re.I):
        yield "requirement", quote


def _attributes(
    title: str, quote: str, base: date | None
) -> Iterator[tuple[str, str | None, str, str]]:
    action = bool(ACTION.search(quote))
    cp = title.startswith("КТ-")
    moved = bool(TRANSFER.search(quote))
    has_date = bool(DATE.search(quote))
    if not (action or cp or moved or (has_date and TEMPORAL.search(quote))):
        return
    if has_date or moved or re.search(r"срок|дедлайн|сдать|сдавать", quote, re.I):
        yield ("deadline", *_due(quote, base))
    elif title == "Видео защиты" and action:
        yield ("deadline", None, "unknown", "Указан способ сдачи, срок не назван")
    for attribute, value in _properties(quote):
        yield attribute, value, "text", "Прямое упоминание в материале"


def extract(text: str, locator: dict[str, Any]) -> list[dict[str, Any]]:
    """Только кандидаты с дословной цитатой. Доверие и принятие проверяются отдельно."""
    base = _publication(locator)
    result = []
    for title, quote in _clauses(text):
        for attribute, value, precision, reason in _attributes(title, quote, base):
            result.append(
                {
                    "title": title,
                    "attribute": attribute,
                    "value": value,
                    "quote": quote,
                    "precision": precision,
                    "reason": reason,
                }
            )
    return result


def subject(question: str) -> str | None:
    """Разрешаем только названное событие, без переноса сроков между событиями."""
    point = CP.search(question)
    return f"КТ-{_number(point)}" if point else _event(question)
