"""US-008. Поэтапная очередь с возобновлением и арендой в PostgreSQL."""

import json
import logging
import random
import re
import threading
import time
from uuid import uuid4

from sqlalchemy.exc import SQLAlchemyError

from . import analysis, domain, ingestion, openrouter, providers, remote_media
from .db import Connection, Row, digest, encode, engine, first, rows, storage


def claim() -> Row:
    with engine.begin() as db:
        return first(
            db,
            """WITH picked AS (SELECT id FROM jobs WHERE
          (state IN ('queued','retry_wait') AND available<=now()) OR
          (state='running' AND lease<=now()) ORDER BY id FOR UPDATE SKIP LOCKED LIMIT 1)
          UPDATE jobs SET token=:t,state='running',attempts=attempts+1,error=NULL,
          heartbeat=now(),lease=now()+interval '30 seconds'
          FROM picked WHERE jobs.id=picked.id RETURNING jobs.*""",
            t=uuid4().hex,
        )


def guard(db: Connection, j: Row) -> Row:
    record = first(
        db,
        """SELECT s.*,c.timezone FROM jobs j JOIN sources s ON j.source_id=s.id JOIN courses c ON s.course_id=c.id
    WHERE j.id=:i AND j.token=:t AND j.state='running' AND j.lease>now() FOR UPDATE OF j""",
        i=j["id"],
        t=j["token"],
    )
    if not record:
        raise RuntimeError("Аренда завершилась")
    return record


def heartbeat(j: Row, stop: threading.Event) -> None:
    while not stop.wait(3):
        try:
            with engine.begin() as db:
                if not first(
                    db,
                    "UPDATE jobs SET heartbeat=now(),lease=now()+interval '30 seconds' WHERE token=:t AND state='running' AND lease>now() RETURNING id",
                    t=j["token"],
                ):
                    stop.set()
        except SQLAlchemyError:
            stop.set()


def step(db: Connection, j: Row, phase: str, **stats: object) -> None:
    rows(
        db,
        "INSERT INTO steps(job_id,step,attempt,stats) VALUES(:i,:p,:a,CAST(:s AS jsonb))",
        i=j["id"],
        p=j["step"],
        a=j["attempts"],
        s=encode(stats),
    )
    rows(db, "UPDATE jobs SET step=:p WHERE id=:i", i=j["id"], p=phase)
    j["step"] = phase


def fragment(db: Connection, s: Row, part: Row, seq: int) -> None:
    loc, body = part["locator"], part["text"]
    if not body.strip() or "\x00" in body:
        raise ValueError("Недопустимый текст фрагмента")
    fid = first(
        db,
        """INSERT INTO fragments(source_id,seq,text,locator,cleaned) VALUES(:s,:n,:b,CAST(:l AS jsonb),:norm)
        ON CONFLICT DO NOTHING RETURNING id""",
        s=s["id"],
        n=seq,
        b=body,
        l=encode(loc),
        norm=" ".join(body.casefold().split()),
    )
    if loc["type"] != "telegram" or not fid:
        return
    key = {"c": s["course_id"], "chat": loc["chat_id"], "m": loc["message_id"]}
    rows(db, "SELECT id FROM courses WHERE id=:c FOR NO KEY UPDATE", **key)
    revision = first(
        db,
        """INSERT INTO revisions(course_id,chat_id,message_id,fingerprint,modified,revision)
        VALUES(:c,:chat,:m,:h,:d,1+(SELECT count(*) FROM revisions WHERE course_id=:c AND chat_id=:chat AND message_id=:m))
        ON CONFLICT(course_id,chat_id,message_id,fingerprint) DO UPDATE SET fingerprint=excluded.fingerprint RETURNING *""",
        **key,
        h=digest(body),
        d=loc.get("edited") or loc.get("published"),
    )
    rows(db, "INSERT INTO origins VALUES(:r,:f)", r=revision["id"], f=fid["id"])
    loc["revision"] = revision["revision"]
    rows(
        db,
        "UPDATE fragments SET locator=CAST(:l AS jsonb),current=false WHERE id=:i",
        i=fid["id"],
        l=encode(loc),
    )


def read_source(j: Row, s: Row, stop: threading.Event) -> None:
    path = storage / s["file_key"]
    if s["kind"] == "mp4":
        for end, duration, parts in providers.transcribe(
            path, s["language"], j["offset_ms"], stop.is_set
        ):
            with engine.begin() as db:
                guard(db, j)
                for p in parts:
                    loc = p["locator"]
                    if not 0 <= loc["start_ms"] < loc["end_ms"] <= duration:
                        raise ValueError("Время вне записи")
                    fragment(db, s, p, loc["start_ms"])
                rows(db, "UPDATE sources SET duration_ms=:d WHERE id=:s", d=duration, s=s["id"])
                rows(db, "UPDATE jobs SET offset_ms=:e WHERE id=:i", e=end, i=j["id"])
    else:
        items = ingestion.parse(path, s["kind"], s["timezone"], s["chat_id"])
        with engine.begin() as db:
            guard(db, j)
            for i, part in enumerate(items):
                fragment(db, s, part, i)
    with engine.begin() as db:
        guard(db, j)
        step(db, j, "index")


def index(j: Row, s: Row) -> None:
    config = openrouter.settings()
    warning = ""
    if config.embedding_provider != "off":
        while True:
            with engine.begin() as db:
                guard(db, j)
                candidates = rows(
                    db,
                    "SELECT id,text FROM fragments WHERE source_id=:s AND (embedding IS NULL OR model IS DISTINCT FROM :model) ORDER BY seq LIMIT 16",
                    model=config.embedding_model,
                    s=s["id"],
                )
            if not candidates:
                break
            try:
                vectors = providers.embed([f["text"] for f in candidates])
            except (RuntimeError, ValueError):
                warning = "Не удалось создать векторный индекс. Поиск по словам доступен."
                break
            with engine.begin() as db:
                guard(db, j)
                for f, v in zip(candidates, vectors, strict=True):
                    rows(
                        db,
                        "UPDATE fragments SET embedding=CAST(:v AS vector),model=:m WHERE id=:i",
                        v=json.dumps(v),
                        m=config.embedding_model,
                        i=f["id"],
                    )
    with engine.begin() as db:
        guard(db, j)
        step(
            db,
            j,
            "extract",
            provider=config.embedding_provider,
            model=config.embedding_model,
            warning=warning,
        )
        if warning:
            j["warning"] = warning


def link_fact(db: Connection, cid: int, f: Row, fact: Row) -> None:
    if not fact["quote"] or fact["quote"] not in f["text"]:
        raise ValueError("Цитата вне исходного текста")
    aid = first(
        db,
        "INSERT INTO assignments(course_id,title) VALUES(:c,:t) ON CONFLICT(course_id,title) DO UPDATE SET title=excluded.title RETURNING id",
        c=cid,
        t=fact["title"],
    )["id"]
    row = first(
        db,
        """INSERT INTO claims(assignment_id,attribute,value,precision,reason) VALUES(:a,:attribute,:value,:precision,:reason)
    ON CONFLICT(assignment_id,attribute,value) DO UPDATE SET value=excluded.value RETURNING id""",
        a=aid,
        **fact,
    )
    rows(
        db,
        "INSERT INTO evidence VALUES(:c,:f,:q) ON CONFLICT DO NOTHING",
        c=row["id"],
        f=f["id"],
        q=fact["quote"],
    )


def refresh(db: Connection, cid: int) -> None:
    rows(
        db,
        """WITH ranked AS (
        SELECT o.fragment_id, row_number() OVER (PARTITION BY r.chat_id,r.message_id ORDER BY r.modified DESC NULLS LAST,r.revision DESC,o.fragment_id) AS n
        FROM revisions r JOIN origins o ON o.revision_id=r.id JOIN fragments f ON f.id=o.fragment_id
        JOIN sources s ON s.id=f.source_id WHERE r.course_id=:c AND s.status='ready')
        UPDATE fragments f SET current=(ranked.n=1) FROM ranked WHERE f.id=ranked.fragment_id""",
        c=cid,
    )


def _remote_batch(j: Row, batch: list[Row], stop: threading.Event) -> analysis.Analysis:
    """Проверяем аренду и отмену также перед единственным исправлением ответа."""

    def attempt(repair: bool) -> analysis.Analysis:
        if stop.is_set():
            raise RuntimeError("Обработка отменена.")
        with engine.begin() as db:
            guard(db, j)
        return analysis.analyze(batch, repair=repair)

    try:
        return attempt(False)
    except openrouter.InvalidAnswer:
        return attempt(True)


def _analyze(j: Row, fragments: list[Row], stop: threading.Event) -> analysis.Analysis:
    """Инференс между транзакциями. Сверяем аренду перед каждой следующей пачкой."""
    result = analysis.Analysis([], [])
    configured = openrouter.settings().remote
    remote = configured
    fallback = 0
    warning = ""
    summaries: list[list[int]] = []
    for start in range(0, len(fragments), analysis.BATCH_SIZE):
        if stop.is_set():
            raise RuntimeError("Обработка отменена.")
        batch = fragments[start : start + analysis.BATCH_SIZE]
        if remote:
            try:
                selected = _remote_batch(j, batch, stop)
                result.facts.extend(selected.facts)
                summaries.append(selected.summary)
                continue
            except openrouter.Unavailable as exc:
                warning = str(exc)
                # Сбой формата относится к конкретной пачке. При отказе сервиса останавливаем запросы.
                remote = isinstance(exc, openrouter.InvalidAnswer)
        if configured:
            fallback += len(batch)
        for f in batch:
            facts = (
                analysis.verified_facts(f, set())
                if configured
                else domain.extract(f["text"], f["locator"])
            )
            result.facts.extend((f["id"], fact) for fact in facts)
    if fallback:
        j["warning"] = (
            f"{warning} Только правилами обработано {fallback} из {len(fragments)} фрагментов."
        )
        j["fallback_fragments"] = fallback
    # Сначала по одной опорной цитате из разных частей длинной записи.
    for rank in range(analysis.SUMMARY_LIMIT):
        result.summary.extend(ids[rank] for ids in summaries if rank < len(ids))
    result.summary = result.summary[: analysis.SUMMARY_LIMIT]
    return result


def _save_summary(db: Connection, sid: int, selected: list[int]) -> None:
    rows(
        db,
        """UPDATE fragments SET locator=locator-'summary_rank'
                WHERE source_id=:s AND locator ? 'summary_rank'""",
        s=sid,
    )
    for rank, fid in enumerate(selected):
        rows(
            db,
            """UPDATE fragments SET locator=locator || jsonb_build_object('summary_rank',CAST(:n AS int))
                    WHERE source_id=:s AND id=:i""",
            s=sid,
            i=fid,
            n=rank,
        )


def publish(j: Row, stop: threading.Event) -> None:
    with engine.begin() as db:
        source = guard(db, j)
        fragments = rows(
            db,
            "SELECT id,locator,text FROM fragments WHERE source_id=:s ORDER BY seq",
            s=source["id"],
        )
    by_id = {f["id"]: f for f in fragments}
    result = _analyze(j, fragments, stop)
    config = openrouter.settings()
    with engine.begin() as db:
        s = guard(db, j)
        cid = s["course_id"]
        rows(db, "SELECT id FROM courses WHERE id=:c FOR NO KEY UPDATE", c=cid)
        step(
            db,
            j,
            "verify",
            facts=len(result.facts),
            provider=config.llm_provider if config.remote else "rules",
            model=config.llm_model if config.remote else "",
            summary=len(result.summary),
            fallback_fragments=j.get("fallback_fragments", 0),
            warning=j.get("warning"),
        )
        for fid, fact in result.facts:
            link_fact(db, cid, by_id[fid], fact)
        if result.summary or not j.get("fallback_fragments"):
            _save_summary(db, s["id"], result.summary)
        step(db, j, "publish", fragments=len(fragments))
        status = "NO_SPEECH" if not fragments and s["kind"] == "mp4" else "ready"
        rows(db, "UPDATE sources SET status=:st WHERE id=:s", st=status, s=s["id"])
        if s["kind"] == "telegram":
            refresh(db, cid)
        if s["kind"] == "mp4" and fragments:
            lead = by_id[result.summary[0]] if result.summary else fragments[0]
            excerpt = lead["text"].strip()
            topic = " ".join(re.findall(r"[\w-]+", excerpt)[:6])
            rows(
                db,
                """UPDATE lessons SET title=CASE WHEN title LIKE 'Занятие %' THEN :title ELSE title END,
            topic=CASE WHEN topic='' THEN :topic ELSE topic END
            WHERE NOT edited AND id IN (SELECT lesson_id FROM lesson_sources WHERE source_id=:s)""",
                title=excerpt[:90],
                topic=topic,
                s=s["id"],
            )
        step(db, j, "done", status=status)
        rows(
            db,
            "UPDATE jobs SET state='succeeded',finished=now(),token=NULL,error=:w WHERE id=:i",
            w=j.get("warning"),
            i=j["id"],
        )


def fail(j: Row, reason: str, retry: bool) -> None:
    state = "retry_wait" if retry and j["attempts"] < 3 else "failed"
    with engine.begin() as db:
        record = first(
            db,
            """UPDATE jobs SET error=:e,state=:state,token=NULL,available=now()+(:delay*interval '1 second')
        WHERE token=:t AND state='running' RETURNING source_id""",
            t=j["token"],
            state=state,
            e=reason,
            delay=2 ** min(3, j["attempts"]) + random.random(),
        )
        if record:
            rows(
                db,
                "UPDATE sources SET status=:st WHERE id=:s AND status<>'ready'",
                st=state,
                s=record["source_id"],
            )


def process(j: Row) -> None:
    stop = threading.Event()
    beat = threading.Thread(target=heartbeat, args=(j, stop), daemon=True)
    beat.start()
    start = time.monotonic()
    try:
        if j["attempts"] > 3:
            raise ValueError("Исчерпаны попытки, повторите вручную")
        with engine.begin() as db:
            s = guard(db, j)
            if j["step"] == "validate":
                if not (storage / s["file_key"]).is_file():
                    raise ValueError("Файл недоступен")
                step(db, j, "parse")
        if j["step"] == "parse":
            read_source(j, s, stop)
        if j["step"] == "index":
            index(j, s)
        publish(j, stop)
    except (ValueError, remote_media.TranscriptError) as exc:
        fail(j, str(exc)[:180], False)
    except RuntimeError as exc:
        fail(j, str(exc)[:180], True)
    except Exception as exc:
        logging.error(encode({"job_id": j["id"], "error": type(exc).__name__}))
        fail(j, "Ошибка обработки. Проверьте формат, хранилище и модель", True)
    finally:
        stop.set()
        print(
            encode(
                {
                    "job_id": j["id"],
                    "request_id": j["request_id"],
                    "correlation_id": j["request_id"],
                    "step": j["step"],
                    "seconds": time.monotonic() - start,
                }
            ),
            flush=True,
        )


def tick() -> bool:
    if not (j := claim()):
        return False
    process(j)
    return True


def run() -> None:
    openrouter.settings()
    while True:
        try:
            if not tick():
                time.sleep(0.4)
        except SQLAlchemyError:
            logging.error("database_unavailable")
            time.sleep(3)


if __name__ == "__main__":
    run()
