"""Локальные учебные материалы. Публичные идентификаторы не задают пути на диске."""

from contextlib import ExitStack
from io import BytesIO
from pathlib import Path
from unicodedata import normalize
from urllib.parse import quote
from zipfile import ZIP_DEFLATED, ZipFile

from fastapi import APIRouter, Request, Response
from fastapi.responses import FileResponse
from pydantic import BaseModel

from . import imports
from .auth import User
from .db import Connection, Problem, Row, demo, engine, first, rows
from .ingestion import archive

router = APIRouter(prefix="/examples", tags=["Учебные примеры"])
ROOT = Path(__file__).resolve().parents[2] / "examples" / "ru"
ZIP = {"application/zip": {"schema": {"type": "string", "format": "binary"}}}


class Example(BaseModel):
    slug: str
    name: str
    semester: str = "Зима 2026/27"
    chat_id: str
    author_id: str
    files: list[str]
    update: str | None = None


class Imported(BaseModel):
    course_id: int
    batch_id: int


def _materials(lecture: str, seminar: str) -> list[str]:
    return [
        "01 Объявления.zip",
        "02 Практикум.pdf",
        lecture + ".mp4",
        seminar + ".mp4",
        seminar + ".txt",
    ]


EXAMPLES = [
    Example(
        slug="algorithms",
        name="Алгоритмы",
        chat_id="8101",
        author_id="user81",
        files=_materials("Двоичный поиск 2026-12-07 1000", "Сортировка вставками 2026-12-14 1000"),
        update="Алгоритмы - перенос КТ-1.zip",
    ),
    Example(
        slug="databases",
        name="Базы данных",
        chat_id="8201",
        author_id="user82",
        files=_materials("Первичный ключ 2026-12-08 1200", "Связи таблиц 2026-12-15 1200"),
    ),
    Example(
        slug="design",
        name="Дизайн интерфейсов",
        chat_id="8301",
        author_id="user83",
        files=_materials("Подписи полей 2026-12-09 1600", "Сообщения об ошибках 2026-12-16 1600"),
    ),
]


@router.get("")
def examples(user: User) -> list[Example]:
    if not demo:
        raise Problem(404, "Учебные примеры отключены", "not_found")
    return EXAMPLES


def _example(user: int, slug: str) -> Example:
    for example in examples(user):
        if slug == example.slug:
            return example
    raise Problem(404, "Учебный пример не найден", "not_found")


def _path(folder: str, name: str) -> Path:
    # При копировании с macOS в контейнер буква «й» может быть записана двумя символами.
    for form in ("NFC", "NFD"):
        path = ROOT / normalize(form, folder) / normalize(form, name)
        if not path.parent.is_symlink() and not path.is_symlink() and path.is_file():
            return path
    raise Problem(503, "Не хватает файлов учебного примера", "example_missing")


@router.get("/{slug}/download", response_class=Response, responses={200: {"content": ZIP}})
def download(user: User, slug: str) -> Response:
    """Распакуйте комплект и выберите все пять файлов при импорте."""
    example = _example(user, slug)
    stream = BytesIO()
    with ZipFile(stream, "w", compression=ZIP_DEFLATED) as bundle:
        for name in example.files:
            bundle.write(_path(example.name, name), arcname=name)
    return Response(
        stream.getvalue(),
        media_type="application/zip",
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(example.name)}.zip"},
    )


@router.get("/{slug}/update", response_class=FileResponse, responses={200: {"content": ZIP}})
def update(user: User, slug: str) -> FileResponse:
    """Загрузите этот ZIP в уже созданный курс для проверки переноса срока."""
    name = _example(user, slug).update
    if not name:
        raise Problem(404, "Для этого примера нет переноса", "not_found")
    return FileResponse(_path("Перенос", name), filename=name, media_type="application/zip")


def _new_course(db: Connection, user: int, example: Example) -> int:
    # Совпадение имени не даёт разрешения изменить материалы или доверенных авторов.
    suffix = ""
    n = 0
    while True:
        course = first(
            db,
            """INSERT INTO courses(owner,name,semester,timezone)
               VALUES(:u,:n,:s,'Europe/Moscow') ON CONFLICT DO NOTHING RETURNING id""",
            u=user,
            n=example.name + suffix,
            s=example.semester,
        )
        if course:
            rows(
                db,
                "INSERT INTO trusted_authors(course_id,chat_id,author_id) VALUES(:c,:h,:a)",
                c=course["id"],
                h=example.chat_id,
                a=example.author_id,
            )
            return int(course["id"])
        n += 1
        suffix = " (пример)" if n == 1 else f" (пример {n})"


def _accept(db: Connection, user: int, example: Example, rid: str, cleanup: ExitStack) -> Imported:
    paths = {name: _path(example.name, name) for name in example.files}
    # Копия должна содержать один экспорт, а не произвольный архив с вложениями.
    try:
        kind = archive(paths["01 Объявления.zip"])
    except ValueError as exc:
        raise Problem(503, "Повреждён учебный экспорт Telegram", "example_invalid") from exc
    if kind != "telegram":
        raise Problem(503, "Не найден учебный экспорт Telegram", "example_invalid")
    files: list[Row] = [
        {"name": name, "size": path.stat().st_size, "language": "ru", "demo_example": example.slug}
        for name, path in paths.items()
    ]
    cid = _new_course(db, user, example)
    batch = imports.create(db, user, cid, files)
    for item in batch["items"]:
        with paths[item["name"]].open("rb") as stream:
            result = imports.accept(db, {**item, "owner": user}, stream, rid)
        key = first(
            db,
            "SELECT file_key FROM sources WHERE id=:i AND course_id=:c",
            i=result["source_id"],
            c=cid,
        )["file_key"]
        cleanup.callback((imports.storage / key).unlink, missing_ok=True)
    rows(db, "UPDATE batches SET completed=true WHERE id=:b", b=batch["id"])
    return Imported(course_id=cid, batch_id=batch["id"])


@router.post(
    "/{slug}/import",
    status_code=202,
    responses={
        202: {
            "headers": {
                "X-LectureMind-Created": {
                    "description": "Единица, если запрос впервые создал этот курс",
                    "schema": {"type": "string", "enum": ["1"]},
                }
            }
        }
    },
)
def import_example(user: User, slug: str, request: Request, response: Response) -> Imported:
    """Создать личную копию один раз и передать файлы на обычную фоновую обработку."""
    example = _example(user, slug)
    with imports.TRANSFERS, ExitStack() as cleanup:
        with engine.begin() as db:
            rows(db, "SELECT pg_advisory_xact_lock(4836903,:u)", u=user)
            # Метку партии создаёт только сервер, обычная загрузка её не принимает.
            previous = first(
                db,
                """SELECT b.course_id,b.id batch_id FROM batches b
                   JOIN courses c ON c.id=b.course_id
                   JOIN items i ON i.batch_id=b.id
                   WHERE b.owner=:u AND c.owner=:u AND b.completed
                   AND i.options->>'demo_example'=:slug LIMIT 1""",
                u=user,
                slug=slug,
            )
            if previous:
                # Повторный выбор примера возвращает сохранённый курс без повторной обработки.
                rows(
                    db,
                    "UPDATE courses SET archived=false WHERE id=:c AND owner=:u AND archived",
                    c=previous["course_id"],
                    u=user,
                )
                return Imported(**previous)
            result = _accept(db, user, example, request.state.rid, cleanup)
        # Файлы остаются только после успешной фиксации партии и заданий в БД.
        cleanup.pop_all()
        response.headers["X-LectureMind-Created"] = "1"
        return result
