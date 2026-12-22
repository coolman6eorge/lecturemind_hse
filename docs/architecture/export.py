"""Исходник D-01…05 и S-01…03. Воспроизведение — make diagrams."""

from html import escape
from pathlib import Path

HERE = Path(__file__).parent
INK, TEAL, MUTED = "#112E45", "#006557", "#456076"


class Drawing:
    def __init__(self, key: str, title: str, note: str, legend: str, adrs: str):
        self.key = key
        self.out = [
            '<svg xmlns="http://www.w3.org/2000/svg" width="1280" height="760" viewBox="0 0 1280 760">',
            '<defs><marker id="tip" markerWidth="8" markerHeight="8" refX="7" refY="4" orient="auto-start-reverse"><path d="M0,0 L7,4 L0,8 Z" fill="#006557"/></marker></defs>',
            '<rect width="100%" height="100%" fill="white"/>',
            '<g font-family="Arial, Helvetica, sans-serif">',
        ]
        self.text(42, 44, key + "    " + title, 30, INK, True)
        self.text(1238, 41, "LECTUREMIND    /    v1    /    22.12.2026", 16, MUTED, True, "end")
        self.text(42, 82, note, 19, MUTED)
        self.text(42, 712, legend, 16, MUTED)
        self.text(42, 740, "Владелец — автор проекта    •    Проектное решение", 16, MUTED)
        for i, index in enumerate(adrs):
            name = f"ADR-0{index}"
            self.out.append(f'<a href="../adr/{name}.md">')
            self.text(734 + i * 95, 740, name, 16, TEAL, True)
            self.out.append("</a>")
        self.out.append('<a href="../requirements/nfr.md">')
        self.text(1238, 740, "Реестр НФТ ↗", 16, TEAL, True, "end")
        self.out.append("</a>")

    def text(self, x, y, value, size=17, fill=INK, bold=False, align="start"):
        weight = 700 if bold else 400
        self.out.append(
            f'<text x="{x}" y="{y}" text-anchor="{align}" font-size="{size}" font-weight="{weight}" fill="{fill}">{escape(value)}</text>'
        )

    def frame(self, x, y, w, h, color="#e7f2ef", stroke="none"):
        self.out.append(
            f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="7" fill="{color}" stroke="{stroke}"/>'
        )

    def arrow(self, x, y, x2, y2, label, backwards=False, dashed=False):
        start = 'marker-start="url(#tip)"' if backwards else ""
        dash = 'stroke-dasharray="7 5"' if dashed else ""
        self.out.append(
            f'<line x1="{x}" y1="{y}" x2="{x2}" y2="{y2}" stroke="{TEAL}" stroke-width="2" marker-end="url(#tip)" {start} {dash}/>'
        )
        self.text((x + x2) // 2, y - 11, label, 16, TEAL, True, "middle")

    def save(self):
        (HERE / f"{self.key}.svg").write_text("\n".join([*self.out, "</g></svg>\n"]))


def system(key, title, note, adrs, rows):
    d = Drawing(
        key,
        title,
        note,
        "Стрелка задаёт направление передачи. Слева отправитель, справа получатель. Подпись указывает протокол или действие.",
        adrs,
    )
    for i, (sender, via, receiver, description) in enumerate(rows):
        y = 110 + i * 95
        d.frame(42, y, 1196, 83, "#f2f6f9" if i % 2 == 0 else "#f2f8f6")
        d.text(64, y + 32, sender, 20, INK, True)
        d.text(64, y + 61, description[0], 17, MUTED)
        d.arrow(454, y + 49, 792, y + 49, via)
        d.text(822, y + 32, receiver, 20, INK, True)
        d.text(822, y + 61, description[1], 17, MUTED)
    d.save()


def sequence(key, title, note, adrs, parties, events):
    d = Drawing(
        key,
        title,
        note,
        "Время идёт сверху вниз. Вертикаль обозначает участника, сплошная стрелка — запрос, пунктирная — результат.",
        adrs,
    )
    cols = (151, 477, 803, 1129)
    for x, label in zip(cols, parties):
        d.frame(x - 124, 110, 248, 45)
        d.text(x, 140, label, 19, TEAL, True, "middle")
        d.out.append(
            f'<path d="M{x} 155 V680" stroke="#bccfd9" stroke-width="2" stroke-dasharray="5 6"/>'
        )
    for i, (a, b, label) in enumerate(events):
        y = 203 + i * 58
        d.arrow(
            cols[a],
            y,
            cols[b],
            y,
            f"{i + 1}. {label}",
            dashed=(i + 1 in {"S-01": {3, 7}, "S-02": {3, 5, 7}, "S-03": {4, 6, 8}}[key]),
        )
    d.save()


system(
    "D-01",
    "В границах личного курса",
    "Студент сам передаёт экспорт. У сервиса нет доступа к аккаунту в мессенджере и к вузовской системе.",
    "124",
    [
        (
            "Telegram Desktop",
            "Локальный ZIP",
            "Студент",
            ("Внешняя программа", "Проверяет состав архива до отправки"),
        ),
        (
            "Студент",
            "HTTP • multipart или PUT",
            "LectureMind",
            ("Браузер или клиент API", "NFR-004 • проверка сессии и курса"),
        ),
        (
            "Диск студента",
            "Выбор файлов в браузере",
            "Импорт LectureMind",
            ("Записи, документы, расшифровки", "NFR-002 • партия до 100 файлов"),
        ),
        (
            "LectureMind",
            "HTTP • внутренний адрес",
            "Локальная модель • полный режим",
            ("Только разрешённые выдержки", "NFR-012 • один запрос до 60 секунд"),
        ),
        (
            "LectureMind",
            "JSON и фрагменты файла",
            "Студент",
            ("Версии сроков, цитаты, предупреждения", "NFR-011 • проверяет контекст до решения"),
        ),
        (
            "Автор проекта",
            "Compose • локальный доступ",
            "Стенд LectureMind",
            ("Управляет сервисом и копиями", "NFR-006 • проверка готовности"),
        ),
    ],
)

system(
    "D-02",
    "Где действуют ограничения",
    "Публичная граница проходит перед API. PostgreSQL, файлы и воркер доступны только внутри стенда.",
    "1234",
    [
        (
            "Браузер",
            "HTTP • /api/v1",
            "FastAPI",
            ("Недоверенные байты и идентификаторы", "NFR-004 • владелец, курс, сессия"),
        ),
        (
            "API • приём файла",
            "Поток записи и SHA-256",
            "Том /data",
            ("NFR-002 • квоты на объект и партию", "Внутренний ключ, вне веб-каталога"),
        ),
        (
            "API • статус и постановка",
            "SQL • psycopg",
            "PostgreSQL 16",
            ("NFR-005 • request_id → job_id", "NFR-001 • поиск jobs по ключу id"),
        ),
        (
            "Воркер",
            "SQL • аренда и запись",
            "jobs, steps, fragments, claims",
            ("NFR-003 • токен, продление, 3 попытки", "NFR-009 • срок относится к событию"),
        ),
        (
            "Воркер • полный режим",
            "Процесс и локальные вызовы",
            "FFmpeg, ASR и векторы",
            ("NFR-013 • интервалы исходной записи", "NFR-002 • одна тяжёлая задача"),
        ),
        (
            "API • поиск и ответы",
            "SQL + локальный HTTP",
            "Индекс и выбор выдержек",
            ("NFR-010 • фильтр по занятиям", "NFR-011, NFR-012 • проверка или отказ"),
        ),
    ],
)

system(
    "D-03",
    "Локальный стенд Docker Compose",
    "Базовый профиль. В разработке образ lecturemind:dev. Для испытаний меняются имя проекта, порт, тома и LM_IMAGE.",
    "12",
    [
        (
            "Клиент на этом компьютере",
            "127.0.0.1:8080 → 8000",
            "api • сети edge и private",
            ("Отдельный тестовый порт задаёт LM_PORT", "2 CPU, 2 ГиБ • GET /health/ready"),
        ),
        (
            "Compose",
            "Проверка pg_isready",
            "db • только private",
            ("LM_DB_PASSWORD из окружения", "pgvector/pgvector:pg16 • 2 CPU, 2 ГиБ"),
        ),
        (
            "migrate • образ приложения",
            "Alembic • db:5432",
            "PostgreSQL",
            ("NFR-006 • запускается после pg_isready", "upgrade head, seed только в демо"),
        ),
        (
            "Compose",
            "Успешное завершение migrate",
            "api и worker • общий образ",
            ("NFR-006 • лимит ожидания 240 с", "Python 3.12, UID 10001, FFmpeg"),
        ),
        (
            "worker • только private",
            "SQL • db:5432",
            "db → том database",
            ("4 CPU, 6 ГиБ • один процесс", "NFR-008 • снимок после паузы записей"),
        ),
        (
            "api и worker",
            "Файловая система",
            "Том files → /data",
            ("Приложение с read-only корнем", "NFR-008 • копия с БД, сверка хешей"),
        ),
    ],
)

system(
    "D-04",
    "Проверка и поставка версии",
    "Проверки PR не имеют прав публикации. Поставка идёт с доверенного компьютера. Статус запуска фиксируется в отчёте.",
    "12",
    [
        (
            "Запрос на слияние • PR",
            "Checkout • только чтение",
            "Изолированный runner",
            ("Без доступа к секретам среды", "NFR-007 • фиксированные зависимости"),
        ),
        (
            "Runner • PostgreSQL",
            "make • обязательные шаги",
            "Отчёты и решение о слиянии",
            ("Тесты, сборка, линтер, типы, секреты", "NFR-007 • ошибка блокирует проверку"),
        ),
        (
            "Доверенная версия",
            "Тест и скан образа",
            "Образ с меткой SHA",
            ("КТ-3 • пороги покрытия и аудит", "NFR-014 • единичная сборка"),
        ),
        (
            "Образ после проверок",
            "Push • 127.0.0.1:55092",
            "Локальный registry",
            ("Только на выделенном компьютере", "NFR-014 • фиксируется digest"),
        ),
        (
            "Registry",
            "Pull по digest",
            "lm-cd-stage • 127.0.0.1:58084",
            ("Без пересборки на стенде", "NFR-014 • миграция, ready, smoke"),
        ),
        (
            "Неудачная поставка",
            "Возврат по digest",
            "Предыдущая рабочая версия",
            ("NFR-014 • статус остаётся failed", "Повтор smoke и проверка версии"),
        ),
    ],
)

sequence(
    "S-01",
    "От экспорта к календарю",
    "US-002, US-005. Обработка ZIP асинхронна. Решение владельца отделено от публикации кандидата.",
    "123",
    ["Студент", "API", "PostgreSQL", "Воркер"],
    [
        (0, 1, "ZIP • NFR-002"),
        (1, 2, "Права • источник и очередь"),
        (1, 0, "202 • job_id"),
        (3, 2, "Аренда • NFR-003"),
        (3, 2, "Цитата и кандидат"),
        (0, 1, "GET assignments"),
        (1, 0, "Срок и цитата"),
        (0, 1, "Решение и версия"),
        (1, 2, "Сверка версии + журнал"),
    ],
)
sequence(
    "S-02",
    "Воркер переживает сбой",
    "US-008. Старый исполнитель возобновил работу после истечения аренды. Выдать его результат нельзя.",
    "23",
    ["Воркер A", "PostgreSQL", "Воркер B", "API"],
    [
        (0, 1, "Захват • токен A"),
        (0, 1, "Фиксация шага"),
        (1, 0, "Сбой связи • нет продления"),
        (2, 1, "Перехват через 30 с"),
        (1, 2, "Токен B и шаг • NFR-003"),
        (0, 1, "Запись с токеном A"),
        (1, 0, "Отказ • токен устарел"),
        (2, 1, "Публикация с токеном B"),
        (3, 1, "Чтение статуса • NFR-001"),
    ],
)
sequence(
    "S-03",
    "Как проверить ответ",
    "US-007, US-011. Полный режим. При недоступности модели API отдаёт разрешённые цитаты с предупреждением.",
    "24",
    ["Студент", "API", "PostgreSQL", "Модель"],
    [
        (0, 1, "Вопрос и занятия"),
        (1, 2, "Владелец • NFR-004"),
        (1, 2, "Срок и поиск • NFR-010"),
        (2, 1, "Фрагменты и ссылки"),
        (1, 3, "Выдержки с номерами • 60 с • NFR-012"),
        (3, 1, "JSON с номерами или ошибка"),
        (1, 2, "Сверка • NFR-011"),
        (1, 0, "Ответ или выдержки"),
        (0, 1, "Открыть источник"),
    ],
)


system(
    "D-05",
    "Полный профиль и локальные модели",
    "Дополнение к D-03. Модели монтируются для чтения. Только API имеет выход в сеть edge. Порт модели на хосте закрыт.",
    "124",
    [
        (
            "make models",
            "HTTPS • загрузка весов",
            "Локальный каталог .models",
            ("Только до запуска полного профиля", "NFR-006 • сверка SHA-256 файлов"),
        ),
        (
            "Worker • lecturemind:ai",
            "FFmpeg • моно, 16 кГц",
            "Whisper small • CPU int8",
            ("NFR-002 • части по 60 секунд", "NFR-013 • смещение в исходной записи"),
        ),
        (
            "Worker и API",
            "ONNX • CPU",
            "MiniLM • только чтение весов",
            ("NFR-010 • модель для запроса и данных", "384 координаты, 128 токенов"),
        ),
        (
            "API • lecturemind:ai",
            "HTTP • llm:8080",
            "llama.cpp b13628 • private",
            ("NFR-004 • пронумерованные отрывки", "Qwen2.5 1.5B • 4 CPU и 4 ГиБ"),
        ),
        (
            "llama.cpp • без инструментов",
            "JSON • индексы",
            "API • проверка индексов",
            ("NFR-012 • один запрос до 60 секунд", "NFR-011 • цитаты из хранилища"),
        ),
        (
            "API • при сбое модели",
            "HTTP • статус и цитаты",
            "Браузер студента",
            ("NFR-012 • безопасная деградация", "Надпись об ограничениях поиска"),
        ),
    ],
)
