import asyncio
import os
import threading
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from uuid import uuid4

from fastapi import FastAPI, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.routing import APIRoute
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from starlette.exceptions import HTTPException
from starlette.middleware.base import RequestResponseEndpoint

from . import auth, catalog, decisions, examples, materials, monitoring, openrouter, retrieval
from .db import Problem, Row, demo, encode, engine, first, storage


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    # Не принимаем трафик при ошибке конфигурации. Сетевой запрос не нужен.
    openrouter.settings()
    yield


prefix = "/api/v1"
app = FastAPI(
    lifespan=lifespan,
    title="LectureMind",
    version="1.0",
    description="Личный курс. Операции требуют cookie lm из POST /sessions.",
)
for router in [
    auth.router,
    catalog.router,
    retrieval.router,
    decisions.router,
    materials.router,
    examples.router,
]:
    app.include_router(router, prefix=prefix)


app.include_router(monitoring.router)
slots = threading.BoundedSemaphore(int(os.getenv("LM_TRANSFERS", "2")))


def problem(req: Request, status: int, code: str, msg: str) -> JSONResponse:
    return JSONResponse(
        {"code": code, "message": msg, "request_id": req.state.rid}, status_code=status
    )


@app.exception_handler(Problem)
async def error(req: Request, e: Problem) -> Response:
    return problem(req, e.status, e.code, e.message)


@app.exception_handler(RequestValidationError)
async def invalid(req: Request, e: RequestValidationError) -> Response:
    return problem(req, 422, "validation", "Проверьте поля и формат запроса")


@app.exception_handler(HTTPException)
async def http(req: Request, e: HTTPException) -> Response:
    return problem(req, e.status_code, "http", "Проверьте адрес и формат запроса")


@app.exception_handler(IntegrityError)
async def conflict(req: Request, e: IntegrityError) -> Response:
    return problem(req, 409, "conflict", "Запись уже существует или была изменена")


@app.exception_handler(SQLAlchemyError)
async def unavailable(req: Request, e: SQLAlchemyError) -> Response:
    print(encode({"request_id": req.state.rid, "error": type(e).__name__}))
    return problem(req, 503, "database", "Хранилище недоступно")


@app.middleware("http")
async def observe(req: Request, call_next: RequestResponseEndpoint) -> Response:
    req.state.rid = uuid4().hex
    start = time.monotonic()
    if int(req.headers.get("content-length", "0")) > 8192 * 1024**2 + 65536:
        return problem(req, 413, "size", "Превышен размер файла")
    upload = req.headers.get("content-type", "").startswith("multipart/")
    if upload and not slots.acquire(False):
        return problem(req, 429, "busy", "Повторите после завершения других передач")
    try:
        if upload:
            try:
                await asyncio.to_thread(auth.current, req)
            except Problem as exc:
                return await error(req, exc)
            res = await asyncio.wait_for(call_next(req), 1800)
        else:
            res = await call_next(req)
    except TimeoutError:
        res = problem(req, 408, "timeout", "Истекло время передачи")
    finally:
        if upload:
            slots.release()
    monitoring.requests.labels(req.method, str(res.status_code)).inc()
    monitoring.latency.observe(time.monotonic() - start)
    res.headers["X-Request-ID"] = req.state.rid
    res.headers["Cache-Control"] = "private, no-store"
    res.headers["X-Content-Type-Options"] = "nosniff"
    route = req.scope.get("route")
    print(
        encode(
            {
                "request_id": req.state.rid,
                "correlation_id": req.state.rid,
                "route": route.path if isinstance(route, APIRoute) else "static",
                "status": res.status_code,
                "seconds": time.monotonic() - start,
            }
        )
    )
    return res


@app.get("/health/live")
def live() -> Row:
    return {"ok": True, "version": os.getenv("LM_VERSION", "local"), "demo": demo}


@app.get("/health/ready")
def ready() -> Row:
    with engine.begin() as db:
        rev = first(db, "SELECT version_num FROM alembic_version")
        if not rev or not os.access(storage, os.W_OK):
            raise Problem(503, "Хранилище не готово", "storage")
        return {**live(), "migration": rev["version_num"]}


def mount_web() -> None:
    from pathlib import Path

    from fastapi.staticfiles import StaticFiles

    root = Path("web/dist")
    if root.is_dir():
        app.mount("/", StaticFiles(directory=root, html=True), name="web")


mount_web()
