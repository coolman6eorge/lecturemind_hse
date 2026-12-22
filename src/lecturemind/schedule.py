"""US-010/011. Извлечение локального времени без догадок о времени записи."""

import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo


def infer(name: str, zone: str = "Europe/Moscow") -> dict[str, Any]:
    empty = {"day": None, "clock": None, "precision": "unknown", "basis": "Дата не определена"}
    stamps = re.findall(
        r"(?<!\d)(\d{4}-\d\d-\d\d|\d\d\.\d\d\.\d{4}|GMT\d{8})(?:[ _-](\d\d[.:\-]?\d\d(?:[.:\-]?\d\d)?)(?!\d))?",
        Path(name).stem,
        re.I,
    )
    if not stamps:
        return empty
    if len(stamps) != 1:
        return {**empty, "basis": "Несколько дат в имени"}
    date, clock = stamps[0]
    zoom = date.upper().startswith("GMT")
    cleaned = re.sub(r"\D", "", clock)
    pattern = "GMT%Y%m%d" if zoom else "%d.%m.%Y" if "." in date else "%Y-%m-%d"
    if cleaned:
        pattern += "%H%M%S" if len(cleaned) == 6 else "%H%M"
    try:
        dt = datetime.strptime(date.upper() + cleaned, pattern)
        if zoom and clock:
            dt = dt.replace(tzinfo=timezone.utc).astimezone(ZoneInfo(zone))
    except ValueError:
        return {**empty, "basis": "Некорректная дата или время"}
    return {
        "day": dt.date().isoformat(),
        "clock": dt.time().isoformat() if clock else None,
        "precision": {0: "date", 4: "minute", 6: "second"}[len(cleaned)],
        "basis": "GMT → " + zone if zoom else "Имя файла",
    }


def group(name: str) -> tuple[str | None, int]:
    m = re.match(r"(.+?)[ _.-]+part[ _.-]?(\d{1,4})$", Path(name).stem, re.I)
    return (m[1].casefold(), int(m[2])) if m else (None, 1)
