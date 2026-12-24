"""Декодирование данных US-002, US-003, US-010 без HTTP, БД и запуска вложений."""

import hashlib
import json
import re
import stat
import struct
import unicodedata
import zlib
from datetime import datetime
from pathlib import Path, PurePosixPath
from typing import Any
from zipfile import ZIP_DEFLATED, ZIP_STORED, BadZipFile, ZipFile, ZipInfo
from zoneinfo import ZoneInfo

from bs4 import BeautifulSoup, Tag
from pypdf import PdfReader
from pypdf.errors import PyPdfError

MIB = 1024**2
GIB = 1024**3
TEXT_LIMIT = 8 * MIB
MEMBER_LIMITS = {
    ".mp4": 4 * GIB,
    ".pdf": 64 * MIB,
    **dict.fromkeys((".srt", ".vtt", ".txt", ".json", ".html"), TEXT_LIMIT),
}
HTML_NAME = re.compile(r"messages(\d*)\.html$", re.I)
MONTH_NAMES = (
    "января",
    "февраля",
    "марта",
    "апреля",
    "мая",
    "июня",
    "июля",
    "августа",
    "сентября",
    "октября",
    "ноября",
    "декабря",
)
ARCHIVE_SUFFIXES = {".zip", ".7z", ".rar", ".tar", ".tgz", ".gz", ".bz2", ".xz"}
MAX_FRAGMENTS = 50000
Fragment = dict[str, Any]


def ignored(name: str) -> bool:
    """Служебные каталоги не становятся частью источников."""
    return any(
        s.startswith(".") or s.casefold() in {"__macosx", "thumbs.db", "desktop.ini"}
        for s in name.split("/")
    )


def _check_directory(path: Path) -> None:
    size = path.stat().st_size
    if size > 8 * GIB:
        raise ValueError("ZIP превышает 8 ГиБ")
    # ZipFile создаёт список всех записей уже при открытии. Ограничиваем и
    # центральный каталог до его загрузки, включая вариант ZIP64 для больших MP4.
    with path.open("rb") as f:
        start = max(0, size - 65557)
        f.seek(start)
        tail = f.read()
        pos = tail.rfind(b"PK\x05\x06")
        if pos < 0 or pos + 22 > len(tail):
            raise ValueError("Повреждён заголовок ZIP")
        count, length = struct.unpack_from("<HI", tail, pos + 10)
        if start + pos >= 76:
            f.seek(start + pos - 76)
            z64 = f.read(76)
            if z64[-20:-16] == b"PK\x06\x07":
                if z64[:4] != b"PK\x06\x06":
                    raise ValueError("Неподдерживаемый каталог ZIP64")
                count, length = struct.unpack_from("<QQ", z64, 32)
        if count > 1000 or length > 4 * MIB:
            raise ValueError("ZIP превышает 1000 записей или лимит каталога 4 МиБ")


def _member_limit(item: ZipInfo, seen: set[str]) -> int:
    name = item.orig_filename
    parts = name.removesuffix("/").split("/")
    if (
        len(parts) > 8
        or "\\" in name
        or ":" in name
        or any(x in {"", ".", ".."} for x in parts)
        or any(ord(c) < 32 for c in name)
    ):
        raise ValueError("Опасный путь или превышена глубина ZIP")
    key = unicodedata.normalize("NFC", name.rstrip("/")).casefold()
    if key in seen:
        raise ValueError("Повторяющийся путь в ZIP")
    seen.add(key)
    if stat.S_IFMT(item.external_attr >> 16) not in {0, stat.S_IFDIR, stat.S_IFREG}:
        raise ValueError("Ссылки и специальные файлы в ZIP запрещены")
    if item.flag_bits & 1 or item.compress_type not in {ZIP_DEFLATED, ZIP_STORED}:
        raise ValueError("Не поддерживается шифрование или метод сжатия ZIP")
    suffix = PurePosixPath(name).suffix.lower()
    limit = MEMBER_LIMITS.get(suffix, 4 * GIB)
    if item.file_size > limit or item.file_size > 200 * item.compress_size:
        raise ValueError("Превышен размер файла или коэффициент сжатия ZIP 200×")
    return limit


def _count_stream(z: ZipFile, item: ZipInfo, remaining: int) -> int:
    if PurePosixPath(item.filename).suffix.lower() in ARCHIVE_SUFFIXES:
        raise ValueError("Вложенный архив. Выберите Telegram ZIP отдельно")
    size = 0
    with z.open(item) as f:
        while chunk := f.read(MIB):
            if not size and chunk.startswith((b"PK\x03\x04", b"PK\x05\x06", b"PK\x07\x08")):
                raise ValueError("Вложенный ZIP. Выберите архив чата отдельно")
            size += len(chunk)
            if size > remaining:
                raise ValueError("Превышен лимит распаковки ZIP")
    if size != item.file_size:
        raise ValueError("Некорректный размер вложения ZIP")
    return size


def _chat_candidates(z: ZipFile) -> list[ZipInfo]:
    candidates = {}
    for item in z.infolist():
        if item.is_dir() or ignored(item.filename):
            continue
        path = PurePosixPath(item.filename)
        if path.name.lower() == "result.json" or HTML_NAME.fullmatch(path.name):
            candidates[item] = path
    # Одноимённые документы в files/ принадлежат переписке, а не второму экспорту.
    attachments = {p.parent / "files" for p in candidates.values()}
    return [f for f, path in candidates.items() if attachments.isdisjoint(path.parents)]


def _chat_parts(z: ZipFile) -> list[ZipInfo]:
    pages = _chat_candidates(z)
    results = [f for f in pages if f.filename.lower().endswith(".json")]
    html = [f for f in pages if f.filename.lower().endswith(".html")]
    if len(results) > 1 or len({PurePosixPath(f.filename).parent for f in pages}) > 1:
        raise ValueError("В одном ZIP несколько чатов. Загрузите их по отдельности")
    if sum(f.file_size for f in pages) > 32 * MIB:
        raise ValueError("Текст чата больше 32 МиБ. Экспортируйте по частям")
    if results:
        return results

    return sorted(html, key=_page_number)


def _page_number(f: ZipInfo) -> int:
    n = PurePosixPath(f.filename).stem[8:]
    if len(n) > 6:
        raise ValueError("Неверная нумерация HTML-страниц")
    return int(n or 1)


def archive(path: Path) -> str:
    """Проверяем каталог целиком. В чате читаем только страницы переписки."""
    try:
        _check_directory(path)
        with ZipFile(path) as z:
            seen: set[str] = set()
            if not 0 < len(z.infolist()) <= 1000:
                raise ValueError("Требуется от 1 до 1000 записей в ZIP")
            parts = set(_chat_parts(z))
            total = 0
            for item in z.infolist():
                limit = _member_limit(item, seen)
                if total + item.file_size > 32 * GIB:
                    raise ValueError("Превышен лимит распаковки ZIP")
                if parts and item not in parts:
                    # Даже ZIP-вложения остаются непрочитанными в исходном архиве.
                    total += item.file_size
                    continue
                total += _count_stream(z, item, min(limit, 32 * GIB - total))
            return "telegram" if parts else "zip"
    except (BadZipFile, OSError, zlib.error, NotImplementedError, UnicodeError, EOFError) as e:
        raise ValueError("Повреждённый или неподдерживаемый ZIP") from e


def _normalize_date(value: str) -> str:
    # Telegram Desktop сохраняет title на языке интерфейса, иногда с неразрывными пробелами.
    value = " ".join(value.split())
    match = re.fullmatch(
        r"(\d{1,2}) ([а-яё]+) (\d{4})(?: г\.?)?,? (?:в )?(\d{1,2})(:\d{2}.*)", value, re.I
    )
    if match and match[2].lower() in MONTH_NAMES:
        month = MONTH_NAMES.index(match[2].lower()) + 1
        return f"{match[3]}-{month:02d}-{int(match[1]):02d} {int(match[4]):02d}{match[5]}"
    return re.sub(
        r"^(\d\d?)\.(\d\d?)\.(\d{4}),?",
        lambda m: f"{m[3]}-{int(m[2]):02d}-{int(m[1]):02d}",
        value,
    )


def _date(value: str, zone: ZoneInfo, unix: Any = None) -> datetime | None:
    if unix is not None and unix != "":
        try:
            return datetime.fromtimestamp(int(unix), zone)
        except (OverflowError, OSError, TypeError, ValueError):
            return _date(value, zone)  # Запасное поле старых экспортов.
    if not value:
        return None
    local = _normalize_date(value)
    local = re.sub(r"\s*(?:UTC|GMT)\s*([+-])", r"\1", local)
    try:
        t = datetime.fromisoformat(local)
    except ValueError:
        return None
    return t.replace(tzinfo=zone) if t.tzinfo is None else t.astimezone(zone)


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value is not None else None


def _plaintext(item: Any) -> str:
    if isinstance(item, str):
        return item
    if isinstance(item, list):
        return "".join(_plaintext(child) for child in item)
    if isinstance(item, dict):
        return _plaintext(item.get("text"))
    return ""


def _message_id(value: Any) -> int:
    number = str(value)
    if not re.fullmatch(r"[0-9]{1,18}", number):
        raise ValueError("Неверный номер сообщения Telegram")
    return int(number)


def _json(data: bytes, zone: ZoneInfo, fallback: str) -> list[Fragment]:
    root = json.loads(data.decode("utf-8-sig"))
    if not isinstance(root, dict) or not isinstance(root.get("messages"), list):
        raise ValueError("Для импорта выберите экспорт одного чата Telegram Desktop")
    chat = str(root.get("id") or fallback)
    result = []
    for msg in root["messages"]:
        if not isinstance(msg, dict) or msg.get("type", "message") != "message":
            continue
        text = _plaintext(msg.get("text"))
        if not text.strip():
            continue
        author_id = msg.get("from_id")
        locator = {
            "type": "telegram",
            "chat_id": chat,
            "message_id": _message_id(msg["id"]),
            "author": msg.get("from"),
            "author_id": str(author_id) if author_id else None,
            "reply_to": msg.get("reply_to_message_id"),
            "published": _iso(_date(msg.get("date", ""), zone, msg.get("date_unixtime"))),
            "edited": _iso(_date(msg.get("edited", ""), zone, msg.get("edited_unixtime"))),
            "forwarded": bool(msg.get("forwarded_from") or msg.get("forwarded_from_id")),
        }
        result.append({"text": text, "locator": locator})
    return result


def _content(node: Tag) -> str:
    for br in node.find_all("br"):
        br.replace_with("\n")
    return node.get_text().strip()


def _html(data: bytes, zone: ZoneInfo, chat: str) -> list[Fragment]:
    # Без JavaScript, стилей и загрузки ресурсов. На границе страницы, дня
    # или служебного события восстановление joined-автора прекращается.
    doc = BeautifulSoup(data.decode("utf-8-sig"), "html.parser")
    result = []
    previous: datetime | None = None
    author = None
    for node in doc.select(".message"):
        mid = re.fullmatch(r"message(\d+)", str(node.get("id", "")))
        if not mid or "service" in (node.get("class") or []):
            author = previous = None
            continue
        stamp = node.select_one(".date[title]")
        published = _date(str(stamp.get("title", "")) if stamp else "", zone)
        owner = node.select_one(".body > .from_name")
        if owner:
            author = _content(owner)
        elif not _may_join(node, previous, published):
            author = None
        previous = published
        body = node.select_one(".text")
        if not body or not (text := _content(body)):
            continue
        reply = node.select_one(".reply_to a[href]")
        ref = re.search(r"(?:go_to_)?message(\d+)$", str(reply.get("href", ""))) if reply else None
        locator = {
            "type": "telegram",
            "chat_id": chat,
            "message_id": _message_id(mid[1]),
            "author": author,
            "author_id": None,
            "reply_to": _message_id(ref[1]) if ref else None,
            "published": _iso(published),
            "edited": None,
            "forwarded": node.select_one(".forwarded") is not None,
        }
        result.append({"text": text, "locator": locator})
    return result


def _may_join(node: Tag, old: datetime | None, new: datetime | None) -> bool:
    return (
        "joined" in (node.get("class") or [])
        and old is not None
        and new is not None
        and old <= new
        and old.date() == new.date()
    )


def _telegram(path: Path, zone: ZoneInfo, chat_id: str | None) -> list[Fragment]:
    if archive(path) != "telegram":
        raise ValueError("В ZIP нет экспорта Telegram")
    if not chat_id:
        with path.open("rb") as f:
            chat_id = "local-" + hashlib.file_digest(f, "sha256").hexdigest()
    result = []
    with ZipFile(path) as z:
        for part in _chat_parts(z):
            parser = _json if part.filename.lower().endswith(".json") else _html
            result.extend(parser(z.read(part), zone, chat_id))
    return result


def _chunks(text: str, **locator: Any) -> list[Fragment]:
    """Отсчёт символов с нуля в тексте исходной страницы, без нормализации."""
    result = []
    pos = 0
    while pos < len(text):
        end = min(len(text), pos + 1200)
        if end < len(text):
            split = max(text.rfind(ch, pos + 600, end) for ch in ("\n", " ", "."))
            if split > 0:
                end = split + 1
        if text[pos:end].strip():
            result.append(
                {"text": text[pos:end], "locator": dict(locator, offset=pos, end_offset=end)}
            )
        pos = end
    return result


def _pdf(path: Path) -> list[Fragment]:
    if path.stat().st_size > 64 * MIB:
        raise ValueError("PDF превышает 64 МиБ")
    result = []
    try:
        reader = PdfReader(path)
        if reader.is_encrypted:
            raise ValueError("PDF защищён. Экспортируйте копию без пароля")
        if len(reader.pages) > 2000:
            raise ValueError("Разделите PDF на части до 2000 страниц")
        size = 0
        for n, page in enumerate(reader.pages, 1):
            text = page.extract_text()
            size += len(text)
            if size > TEXT_LIMIT:
                raise ValueError("Разделите PDF на части до 8 млн символов")
            result.extend(_chunks(text, type="pdf", page=n))
    except (PyPdfError, TypeError, IndexError, KeyError, OSError, zlib.error, RecursionError) as e:
        raise ValueError("Повреждён PDF. Повторите экспорт") from e
    if not result:
        raise ValueError("В PDF нет текста. Для скана загрузите версию с распознанным текстом")
    return result


TIMING = re.compile(
    r"(?m)^[ \t]*((?:\d{1,4}:)?\d{2}:\d{2}[,.]\d{3})[ \t]+-->[ \t]+((?:\d{1,4}:)?\d{2}:\d{2}[,.]\d{3})(?:[ \t].*)?$"
)


def _ms(value: str) -> int:
    t, ms = value.replace(",", ".").split(".")
    numbers = list(map(int, t.split(":")))
    if max(numbers[-2:]) > 59:
        raise ValueError("Неверные минуты или секунды субтитров")
    hours = 0 if len(numbers) == 2 else numbers[0]
    return (hours * 3600 + numbers[-2] * 60 + numbers[-1]) * 1000 + int(ms)


def _subtitles(text: str, kind: str) -> list[Fragment]:
    result = []
    for block in re.split(r"\n[ \t]*\n", text):
        cue = TIMING.search(block)
        if not cue:
            if "-->" in block:
                raise ValueError("Повреждены субтитры")
            continue
        start, end = _ms(cue[1]), _ms(cue[2])
        if start >= end:
            raise ValueError("Неверный интервал субтитров")
        result.extend(_chunks(block[cue.end() :].strip(), type=kind, start_ms=start, end_ms=end))
    return result


def parse(path: Path, kind: str, zone: str, chat_id: str | None = None) -> list[Fragment]:
    """Выдаёт исходные фрагменты с координатами, пропуская служебные события."""
    try:
        if kind == "telegram":
            result = _telegram(path, ZoneInfo(zone), chat_id)
        elif kind == "pdf":
            result = _pdf(path)
        elif kind in {"txt", "srt", "vtt"}:
            if path.stat().st_size > TEXT_LIMIT:
                raise ValueError("Текстовый файл превышает 8 МиБ")
            text = path.read_text("utf-8-sig")
            result = _chunks(text, type=kind) if kind == "txt" else _subtitles(text, kind)
        else:
            raise ValueError("Тип файла не поддерживается")
    except (
        json.JSONDecodeError,
        UnicodeError,
        TypeError,
        AttributeError,
        KeyError,
        RecursionError,
    ) as e:
        raise ValueError("Проверьте структуру экспорта и кодировку UTF-8") from e
    if not result:
        raise ValueError("Нет текстовых фрагментов для импорта")
    if len(result) > MAX_FRAGMENTS:
        raise ValueError("Разделите источник на части до 50 000 фрагментов")
    if any("\x00" in row["text"] for row in result):
        raise ValueError("Нулевые байты в тексте. Проверьте кодировку")
    return result
