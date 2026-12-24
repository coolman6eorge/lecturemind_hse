"""ERD-01. Построение по схеме миграции: python3 docs/architecture/erd.py."""

import re
from html import escape
from pathlib import Path

HERE = Path(__file__).parent
DDL = (HERE.parents[1] / "migrations/versions/initial.sql").read_text()
INK, TEAL, MUTED = "#112E45", "#006557", "#456076"
COLUMNS = (
    (
        "Доступ и приём",
        ("users", "sessions", "courses", "trusted_authors", "rules", "batches", "items", "uploads"),
    ),
    ("Занятия и очередь", ("lessons", "lesson_sources", "sources", "jobs", "steps", "fragments")),
    (
        "Доказательства и решения",
        (
            "revisions",
            "origins",
            "assignments",
            "claims",
            "evidence",
            "decisions",
            "conversations",
            "turns",
        ),
    ),
)
NOTES = {
    "courses": "NFR-004 · граница доступа по owner",
    "items": "NFR-002 · received для дозагрузки",
    "sources": "NFR-008 · file_key на файловом томе",
    "jobs": "NFR-003 · token и lease защищают запись",
    "fragments": "NFR-010 · индекс GIN и вектор модели",
    "claims": "NFR-009 · единственный принятый срок",
    "evidence": "NFR-011 · цитата из фрагмента",
}
TABLES = dict(re.findall(r"CREATE TABLE (\w+) \((.+?)\);", DDL, re.S))
# Дополнение исходной схемы из migrations/versions/course_archive.py (lm_002).
TABLES["courses"] += ", archived boolean NOT NULL DEFAULT false"
ORDER = [name for _, names in COLUMNS for name in names]
if sorted(ORDER) != sorted(TABLES):
    raise ValueError("Сверьте состав таблиц с миграцией")
svg: list[str] = []


def text(x: int, y: int, value: str, size: int = 16, fill: str = INK, bold: bool = False) -> None:
    svg.append(
        f'<text x="{x}" y="{y}" font-size="{size}" fill="{fill}" font-weight="{700 if bold else 400}">{escape(value)}</text>'
    )


def fields(name: str) -> list[str]:
    return [s.strip() for s in re.split(r",\s*(?![^()]*\))", TABLES[name])]


def keys(name: str) -> list[str]:
    result = []
    for field in fields(name):
        if field.startswith("PRIMARY KEY"):
            continue
        if field.startswith("UNIQUE"):
            result.append("U* " + field.partition("(")[2][:-1].replace(",", ", "))
        elif " UNIQUE" in field:
            result.append("U " + field.split()[0])
    for key, body in re.findall(r"CREATE (?:UNIQUE )?INDEX (\w+) ON " + name + r"\b([^;]+);", DDL):
        if key == "one_deadline":
            result.extend(["U one_deadline (assignment_id)", "при deadline в состоянии confirmed"])
        elif key == "fts":
            result.append("I fts · GIN to_tsvector(russian, cleaned)")
        else:
            result.append(f"I {key} {body.strip()}")
    return result


def field_row(name: str, x: int, y: int, field: str) -> None:
    column, dtype, *_ = field.split()
    primary = re.search(r"PRIMARY KEY\(([^)]+)\)", TABLES[name])
    pk = "PRIMARY KEY" in field or bool(primary and column in primary[1].split(","))
    optional = "" if pk or "NOT NULL" in field else "?"
    text(x + 13, y, ("◆ " if pk else "") + column, 16, INK, pk)
    text(x + 166, y, dtype + optional, 15, MUTED)
    fk = re.search(r"REFERENCES (\w+)", field)
    if fk:
        target = fk[1]
        action = "×" if " CASCADE" in field else "∅" if "SET NULL" in field else "•"
        svg.append(f'<a href="#{target}">')
        text(x + 250, y, f"→ {target} {action}", 16, TEAL, True)
        svg.append("</a>")


def table(name: str, x: int, y: int) -> int:
    cols = [f for f in fields(name) if not f.startswith(("PRIMARY KEY", "UNIQUE"))]
    indexes = keys(name)
    h = 56 + 23 * len(cols) + 24 * len(indexes) + int(name in NOTES) * 26
    svg.append(
        f'<g id="{name}"><rect x="{x}" y="{y}" width="412" height="{h}" rx="7" stroke="#bfd3da" fill="#f3f8fa"/>'
    )
    svg.append(f'<rect x="{x}" y="{y}" width="412" height="37" rx="7" fill="#d9ece9"/>')
    text(x + 13, y + 25, name, 20, TEAL, True)
    at = y + 59
    for field in cols:
        field_row(name, x, at, field)
        at += 23
    for index in indexes:
        text(x + 13, at, index, 15, TEAL, True)
        at += 24
    if name in NOTES:
        text(x + 13, at, NOTES[name], 16, MUTED)
    svg.append("</g>")
    return y + h + 18


text(24, 44, "ERD-01    Связи данных LectureMind", 30, INK, True)
text(938, 42, "КТ-2    /    v1    /    22.12.2026", 17, MUTED, True)
text(
    24,
    82,
    "PostgreSQL 16 с pgvector. Граница схемы — одна база. Ссылки в таблицах ведут к родителю по id.",
    19,
)
text(
    24,
    116,
    "◆ первичный ключ      ? допускает NULL      U уникальность      U* составной уникальный ключ      I дополнительный индекс",
    17,
    MUTED,
)
text(
    24,
    145,
    "→ внешний ключ N к 1 (для jobs 1 к 1). Удаление родителя     × каскад     ∅ сброс поля в NULL     • запрет при наличии ссылок",
    17,
    MUTED,
)
text(
    24,
    174,
    "В claims значения NULL при проверке уникальности считаются равными. В остальных U* применяется поведение PostgreSQL по умолчанию.",
    16,
    MUTED,
)
bottom = 0
for position, (heading, names) in enumerate(COLUMNS):
    x = 24 + position * 428
    text(x, 222, heading, 22, INK, True)
    y = 244
    for name in names:
        y = table(name, x, y)
    bottom = max(bottom, y)
text(
    24,
    bottom + 24,
    "Владелец — автор проекта    •    Проектное решение    •    Схема lm_002",
    16,
    MUTED,
)
for x, title, url in [
    (805, "ADR-02", "../adr/ADR-02.md"),
    (909, "ADR-03", "../adr/ADR-03.md"),
    (1013, "Реестр НФТ", "../requirements/nfr.md"),
    (1158, "SQL", "../../migrations/versions/initial.sql"),
]:
    svg.append(f'<a href="{url}">')
    text(x, bottom + 24, title + " ↗", 16, TEAL, True)
    svg.append("</a>")
height = bottom + 50
head = f'<svg xmlns="http://www.w3.org/2000/svg" width="1316" height="{height}" viewBox="0 0 1316 {height}"><rect width="100%" height="100%" fill="white"/><g font-family="Arial, Helvetica, sans-serif">'
Path(__file__).with_suffix(".svg").write_text("\n".join([head, *svg, "</g></svg>"]) + "\n")
