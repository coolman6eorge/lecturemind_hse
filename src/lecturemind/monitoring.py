"""NFR-005. Низкая кардинальность меток, без текста и идентификаторов."""

import os
import secrets

from fastapi import APIRouter, Request, Response
from prometheus_client import CollectorRegistry, Counter, Gauge, Histogram, generate_latest

from .db import Problem, engine, first

router = APIRouter()
registry = CollectorRegistry()
requests = Counter("lm_requests", "Запросы", ["method", "status"], registry=registry)
latency = Histogram("lm_request_seconds", "Длительность HTTP", registry=registry)
metrics = {
    key: Gauge("lm_" + key, key, registry=registry)
    for key in ["queue", "errors", "running", "jobs", "retries", "timeouts", "job_seconds"]
}


@router.get("/metrics")
def metrics_endpoint(request: Request) -> Response:
    token = os.getenv("LM_METRICS_TOKEN", "")
    if not token or not secrets.compare_digest(
        request.headers.get("authorization", ""), "Bearer " + token
    ):
        raise Problem(403, "Нужен служебный токен", "forbidden")
    with engine.begin() as db:
        data = first(
            db,
            """SELECT count(*) jobs, count(*) FILTER(WHERE state IN ('queued','retry_wait')) queue,
        count(*) FILTER(WHERE state='running') running, count(*) FILTER(WHERE state='failed') errors,
        count(*) FILTER(WHERE error ILIKE '%время%' OR error ILIKE '%таймаут%') timeouts,
        coalesce(sum(greatest(0,attempts-1)),0) retries,coalesce(sum(EXTRACT(epoch FROM finished-created)),0) job_seconds FROM jobs""",
        )
        for key, val in data.items():
            metrics[key].set(float(val))
    return Response(generate_latest(registry), media_type="text/plain; version=0.0.4")
