"""Карта LectureMind. Запуск python3 docs/requirements/usm.py."""

from html import escape
from pathlib import Path

columns = [
    ("Создать курс", ["001 Личный курс"], "Шаблон курса", "Синхронизация с вузом"),
    (
        "Собрать материалы",
        ["002 Переписка", "003 Документ", "010 Весь семестр"],
        "Уведомления",
        "Прямой доступ к чату",
    ),
    (
        "Проверить источники",
        ["008 Ход обработки", "004 Запись и речь"],
        "Текст на сканах",
        "Опознание по голосу",
    ),
    (
        "Решить, что сдавать",
        ["005 Календарь", "006 Перенос срока"],
        "Напоминания",
        "Официальная оценка",
    ),
    (
        "Сверить ответ",
        ["011 Выбор пар", "007 Ответ и цитаты", "009 Удаление"],
        "Личные закладки",
        "Коллективный чат",
    ),
]
svg = [
    '<svg xmlns="http://www.w3.org/2000/svg" width="1360" height="510" viewBox="0 0 1360 510">',
    '<rect width="100%" height="100%" fill="#f4f7fa"/>',
]


def label(x, y, value, size=17, color="#18334c", weight=400):
    svg.append(
        f'<text x="{x}" y="{y}" fill="{color}" font-family="Arial,sans-serif" '
        f'font-size="{size}" font-weight="{weight}">{escape(value)}</text>'
    )


label(26, 47, "LectureMind   /   Путь студента", 30, weight=700)
label(920, 43, "Автор проекта   ·   КТ-1   ·   1.0   ·   22.12.2026   ·   PLAN", 16)
svg.append('<rect x="14" y="139" width="1332" height="162" rx="8" fill="#144f57"/>')
label(28, 110, "Срез", weight=700)
label(28, 185, "MVP", 20, "white", 700)
label(28, 221, "Обязательно", 16, "white")
label(28, 347, "Позже", weight=700)
label(28, 409, "Вне проекта", weight=700)
for pos, (action, cards, future, excluded) in enumerate(columns):
    x = 170 + pos * 235
    label(x, 110, f"{pos + 1}. {action}", weight=700)
    for row, item in enumerate(cards):
        label(x, 185 + 39 * row, f"US-{item}", 17, "white")
    label(x, 347, future)
    label(x, 409, excluded)
label(
    28,
    472,
    "Шаги читаются слева направо. Номер US ведёт к карточке в stories.md. Срез «Позже» обозначает гипотезы.",
    16,
)
Path(__file__).with_suffix(".svg").write_text("\n".join(svg + ["</svg>"]) + "\n")
