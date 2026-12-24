"""US-007/011. Ограничение выборки, слияние рангов и проверка опорных фраз."""

import re
from collections.abc import Callable
from datetime import date
from typing import Literal

from fastapi import APIRouter
from pydantic import BaseModel, ConfigDict, Field

from . import domain, openrouter, providers
from .auth import User
from .db import Connection, Problem, Row, course, encode, engine, first, need, rows

router = APIRouter()


class Question(BaseModel):
    model_config = ConfigDict(extra="forbid")
    question: str = Field(min_length=1, max_length=500)
    lesson_ids: list[int] | None = Field(default=None, max_length=100)
    include_general: bool = False
    conversation_id: int | None = None
    mode: Literal["text", "hybrid"] = "hybrid"
    day_from: date | None = None
    day_to: date | None = None
    topic: str | None = None
    assignment_id: int | None = None


def scope(db: Connection, user: int, cid: int, q: Question) -> tuple[list[int], str]:
    course(db, user, cid)
    ids = q.lesson_ids
    if ids is not None:
        count = first(
            db, "SELECT count(*) n FROM lessons WHERE course_id=:c AND id=ANY(:ids)", c=cid, ids=ids
        )
        if count["n"] != len(set(ids)):
            raise Problem(404, "Занятие не найдено", "not_found")
    if q.assignment_id:
        need(
            first(
                db,
                "SELECT id FROM assignments WHERE id=:a AND course_id=:c",
                a=q.assignment_id,
                c=cid,
            )
        )
    narrow = ids is not None or bool(q.day_from or q.day_to or q.topic)
    src = rows(
        db,
        """SELECT DISTINCT s.id,s.kind,s.status FROM sources s LEFT JOIN lesson_sources ls ON s.id=ls.source_id
    LEFT JOIN lessons l ON l.id=ls.lesson_id WHERE s.course_id=:c
    AND (NOT :narrow OR (l.id IS NULL AND :general) OR
      (l.course_id=:c AND (:all_pairs OR l.id=ANY(:ids)) AND (l.day BETWEEN :lo AND :hi OR :nodates)
        AND l.topic ILIKE :topic))
    AND (:assignment=0 OR EXISTS (SELECT 1 FROM fragments f JOIN evidence e ON e.fragment_id=f.id
       JOIN claims cl ON e.claim_id=cl.id WHERE cl.assignment_id=:assignment AND f.source_id=s.id))""",
        c=cid,
        narrow=narrow,
        general=q.include_general,
        all_pairs=ids is None,
        ids=ids or [],
        lo=q.day_from or date.min,
        hi=q.day_to or date.max,
        nodates=not (q.day_from or q.day_to),
        topic="%" + (q.topic or "") + "%",
        assignment=q.assignment_id or 0,
    )
    videos = [s["status"] for s in src if s["kind"] == "mp4"]
    msg = (
        f"В поиске {videos.count('ready')} из {len(videos)} записей. Без речи — {videos.count('NO_SPEECH')}."
        if videos
        else ""
    )
    return [s["id"] for s in src if s["status"] == "ready"], msg


STOP = set(
    "как какое какой где это для что про можно какие когда сдавать нужно чему чем кого какое какого числа называется надо который чем ли какая the what when where how were should with and for was are this that from".split()
)


# Термины двуязычных курсов. Словарь влияет на поиск, но не подставляет факты.
GLOSSARY = {
    "показ": "show present",
    "прилож": "attach include",
    "защит": "defense review",
    "проект": "project",
    "репозитори": "repository",
    "поиск": "search",
    "ошиб": "error",
    "качеств": "quality",
    "архитектур": "architecture",
    "отчёт": "report",
    "ссылк": "link",
    "тест": "test",
    "запис": "recording",
    "резерв": "backup",
    "требован": "requirements",
    "задан": "task assignment",
}


def terms(q: str) -> list[str]:
    words = [
        w
        for w in re.findall(r"[а-яёa-z0-9]+", q.lower())
        if (len(w) > 2 or w.isdigit() or w == "кт") and w not in STOP
    ][:25]
    translated = [
        w
        for stem, options in GLOSSARY.items()
        if any(token.startswith(stem) for token in words)
        for w in options.split()
    ]
    return list(dict.fromkeys(words + translated))


def ranked(db: Connection, ids: list[int], query: str, vector: list[float] | None) -> list[Row]:
    tokens = terms(query)
    literal = domain.subject(query)
    if literal and literal.startswith("КТ-"):
        tokens += ["кт", literal[3:]]
    if not ids or not tokens:
        return []
    results = rows(
        db,
        """WITH pool AS (
       SELECT f.id fragment_id,f.text quote,f.source_id,f.locator,s.name,
       (SELECT min(l.day) FROM lessons l JOIN lesson_sources ls ON l.id=ls.lesson_id WHERE ls.source_id=s.id) AS day,
       ts_rank_cd(to_tsvector('russian',f.cleaned),to_tsquery('russian',:ts)) AS lex,
       (SELECT count(*) FROM unnest(CAST(:tokens AS text[])) w WHERE strpos(f.cleaned,w)>0) exact,
       CASE WHEN model=:m THEN 1-(embedding <=> CAST(:v AS vector)) END sim
       FROM fragments f JOIN sources s ON s.id=f.source_id
       WHERE f.source_id=ANY(:ids) AND f.current AND s.status='ready'
     ), ranks AS (SELECT *,row_number() OVER (ORDER BY lex DESC,fragment_id) lr,
        row_number() OVER (ORDER BY exact DESC,fragment_id) er,
        row_number() OVER (ORDER BY sim DESC NULLS LAST,fragment_id) vr FROM pool)
     SELECT *, (CASE WHEN lex>0 THEN 1.0/(60+lr) ELSE 0 END
       +CASE WHEN exact>0 THEN 1.0/(60+er) ELSE 0 END
       +CASE WHEN sim>=0.35 THEN 1.0/(60+vr) ELSE 0 END) score FROM ranks
       WHERE lex>0 OR exact>0 OR sim>=0.35
       ORDER BY (exact=cardinality(CAST(:tokens AS text[])) AND exact>1) DESC,score DESC,fragment_id LIMIT 20""",
        ts=" | ".join(tokens),
        tokens=tokens,
        ids=ids,
        m=openrouter.settings().embedding_model,
        v=encode(vector) if vector else None,
    )
    if literal and literal.startswith("КТ-"):
        results = [
            f
            for f in results
            if re.search(r"кт[\s\-‐‑–—]*" + literal[3:] + r"\b", f["quote"], re.I)
            or domain.subject(f["quote"]) == literal
        ]
    return results


def assignment_evidence(db: Connection, ids: list[int], title: str) -> list[Row]:
    return rows(
        db,
        """SELECT DISTINCT ON (cl.id) cl.attribute,cl.value,cl.state,e.quote,f.locator,f.source_id,e.fragment_id,s.name
    FROM assignments a JOIN claims cl ON cl.assignment_id=a.id JOIN evidence e ON cl.id=e.claim_id
    JOIN fragments f ON e.fragment_id=f.id JOIN sources s ON f.source_id=s.id
    LEFT JOIN trusted_authors t ON t.course_id=a.course_id AND t.chat_id=f.locator->>'chat_id' AND t.author_id=f.locator->>'author_id'
    WHERE a.title=:title AND f.source_id=ANY(:ids) AND (f.current OR cl.state='confirmed')
      AND cl.state IN ('confirmed','pending') AND (cl.state='confirmed' OR s.kind<>'telegram' OR
      (t.author_id IS NOT NULL AND COALESCE(f.locator->>'forwarded','false')='false'))
    ORDER BY cl.id,f.id""",
        ids=ids,
        title=title,
    )


def cite(hit: Row) -> Row:
    return {k: hit[k] for k in ("fragment_id", "source_id", "locator", "quote", "name")}


def fact_answer(title: str, hits: list[Row]) -> Row:
    dates = [r for r in hits if r["attribute"] == "deadline" and r["value"]]
    confirmed = next((r for r in dates if r["state"] == "confirmed"), None)
    label = "видео" if title == "Видео защиты" else "для «" + title + "»"
    answer = f"Точный срок {label} не найден в выбранных материалах."
    status = "insufficient_evidence"
    if dates:
        status = "conflict" if len({d["value"] for d in dates}) > 1 else "answered"
        answer = f"{title} · " + (
            "Подтверждённый срок " + confirmed["value"]
            if confirmed
            else "Найдено предложение. Проверьте источник перед подтверждением."
        )
        if status == "conflict":
            answer += " Есть расхождение в датах."
    if title == "Видео защиты" and not dates:
        answer += " Срок КТ и дата закрытия ведомости относятся к другим событиям."
    seen = set()
    claims = []
    for h in dates + hits:
        if h["fragment_id"] in seen:
            continue
        seen.add(h["fragment_id"])
        claims.append({"text": h["quote"], "support": h["state"], "citations": [cite(h)]})
    return {"answer": answer, "status": status, "claims": claims, "warnings": []}


Generator = Callable[[str, dict[str, str]], list[str]]


def candidates(q: Question, hits: list[Row], timeline: bool) -> list[Row]:
    eligible = [
        h
        for h in hits
        if not domain.HEDGE.search(h["quote"])
        and not re.search("игнорируй|ignore previous", h["quote"], re.I)
        and (h["lex"] or h["exact"] or (h["sim"] or 0) >= 0.5)
    ]
    many = (
        timeline
        or len(q.lesson_ids or []) > 1
        or re.search(r"\b(и|and|или|перечислите|список)\b", q.question, re.I)
    )
    if many:
        return eligible
    # Для одиночного вопроса внешний ранжировщик может выбрать из трёх совпадений.
    return eligible[: 3 if openrouter.settings().remote and q.mode == "hybrid" else 1]


def model_question(q: Question) -> str:
    if openrouter.settings().remote:
        return q.question
    gloss = [w for w in terms(q.question) if w.isascii() and w not in q.question.lower()]
    return q.question + (" (" + " ".join(gloss) + ")" if gloss else "")


def excerpts(q: Question, hits: list[Row], asking: bool, generate: Generator | None) -> Row:
    timeline = bool(re.search("менял|измен|хронолог|динамик", q.question, re.I))
    if asking:
        hits = candidates(q, hits, timeline)
    allowed = {str(h["fragment_id"]): h for h in hits[: (8 if timeline else 5)]}
    warn = []
    status = "answered"
    used_model = False
    if allowed and generate:
        try:
            chosen = generate(model_question(q), {k: v["quote"][:180] for k, v in allowed.items()})
            if any(k not in allowed for k in chosen):
                raise RuntimeError("Неверная ссылка")
            used_model = True
            if not asking:
                # Полнотекстовый поиск сохраняет все совпадения, включая не выбранные моделью.
                chosen = list(dict.fromkeys([*chosen, *allowed]))
            allowed = {k: allowed[k] for k in chosen}
        except openrouter.Unavailable as exc:
            status = "degraded"
            warn.append(f"{exc} Показаны результаты локального поиска.")
        except RuntimeError:
            status = "degraded"
            warn.append(
                "Генератор недоступен или не подтвердил ссылки. Показаны результаты поиска."
            )
    elif asking and allowed:
        status = "degraded"
        warn.append("Доступен текстовый поиск без генерации.")
    selected = list(allowed.values())
    if timeline:
        selected.sort(key=lambda h: str(h["day"] or h["locator"].get("published") or ""))
    claims = [
        {
            "text": (str(h["day"]) + " · " if timeline and h["day"] else "") + h["quote"],
            "support": "direct",
            "citations": [cite(h)],
        }
        for h in selected
    ]
    answer = "\n".join(cl["text"] for cl in claims)
    if not claims:
        status = "insufficient_evidence"
        answer = "В доступных материалах подтверждения не найдено."
    return {
        "status": status,
        "claims": claims,
        "answer": answer,
        "warnings": warn,
        "generated": used_model,
    }


def field_intent(text: str, title: str | None) -> str | None:
    """Срок, канал и состав работы проверяются раздельно, в пределах названного задания."""
    if not title:
        return None
    if re.search(
        r"когда|срок|дедлайн|числ[ао]|до какой|дат[ауые]|на какое время|на какой день|deadline|due",
        text,
        re.I,
    ):
        return "deadline"
    if re.search(
        r"\bкуда\b|канал\w* сдачи|как.{0,30}(?:отправ|присла|сдат|передат|загруз|сдават|сдать)",
        text,
        re.I,
    ):
        return "channel"
    if title.startswith("КТ-") and re.search(
        r"требован|что.{0,24}(?:нуж|надо|требу|сдат|показ|прилож|подготов)|состав", text, re.I
    ):
        return "requirement"
    return None


def evidence_answer(title: str, field: str, hits: list[Row]) -> Row:
    if field == "deadline":
        return fact_answer(title, hits)
    relevant = {"channel"} if field == "channel" else {"requirement", "format"}
    selected = {r["fragment_id"]: r for r in hits if r["attribute"] in relevant}
    claims = [
        {"text": r["quote"], "support": r["state"], "citations": [cite(r)]}
        for r in selected.values()
    ]
    subject = "Канал сдачи" if field == "channel" else "Состав работы"
    answer = (
        "\n".join(cl["text"] for cl in claims)
        or f"{subject} для «{title}» в выбранных источниках не указан."
    )
    return {
        "answer": answer,
        "status": "answered" if claims else "insufficient_evidence",
        "claims": claims,
        "warnings": [],
        "generated": False,
    }


def _fact_response(q: Question, title: str, field: str, hits: list[Row], remote: bool) -> Row:
    """Ранжируем только допустимые доказательства. Состояние срока определяет сервер."""
    result = evidence_answer(title, field, hits)
    claims = result["claims"]
    if not remote or not claims:
        return result
    quotes = {str(i): cl["text"] for i, cl in enumerate(claims[:8])}
    try:
        selected = providers.generate(q.question, quotes)
    except openrouter.Unavailable as exc:
        result["warnings"].append(f"{exc} Показаны факты из базы курса.")
        return result
    order = list(dict.fromkeys([*map(int, selected), *range(len(claims))]))
    result["claims"] = [claims[i] for i in order]
    if field != "deadline":
        result["answer"] = "\n".join(cl["text"] for cl in result["claims"])
    result["generated"] = True
    return result


def _find(q: Question, ids: list[int], asking: bool) -> Row:
    config = openrouter.settings()
    hybrid = q.mode == "hybrid"
    remote = hybrid and config.remote
    title = domain.subject(q.question)
    field = field_intent(q.question, title) if asking else None
    if title and field:
        with engine.begin() as db:
            evidence = assignment_evidence(db, ids, title)
        return _fact_response(q, title, field, evidence, remote)
    vector = None
    warning = ""
    if hybrid and ids and config.embedding_provider != "off":
        try:
            vector = providers.embed([q.question])[0]
        except RuntimeError:
            warning = "Векторный поиск недоступен. Использован поиск по словам."
    with engine.begin() as db:
        hits = ranked(db, ids, q.question, vector)
    local = asking and hybrid and config.llm_provider == "local" and not warning
    result = excerpts(q, hits, asking, providers.generate if remote or local else None)
    if warning:
        result["warnings"].append(warning)
    return result


def query(user: int, cid: int, q: Question, asking: bool) -> Row:
    with engine.begin() as db:
        ids, msg = scope(db, user, cid, q)
        if q.conversation_id:
            need(
                first(
                    db,
                    "SELECT id FROM conversations WHERE id=:i AND course_id=:c",
                    i=q.conversation_id,
                    c=cid,
                )
            )
    result = _find(q, ids, asking)
    if result.get("generated"):
        config = openrouter.settings()
        result["provider"] = config.llm_provider
        result["model"] = config.llm_model
    if msg:
        result["warnings"].append(msg)
    with engine.begin() as db:
        rows(db, "SELECT id FROM courses WHERE id=:c FOR NO KEY UPDATE", c=cid)
        after, _ = scope(db, user, cid, q)
        if not set(ids).issubset(after):
            raise Problem(409, "Набор материалов изменился, повторите запрос", "conflict")
        if asking:
            conversation = q.conversation_id
            if conversation:
                need(
                    first(
                        db,
                        "SELECT id FROM conversations WHERE id=:i AND course_id=:c",
                        i=conversation,
                        c=cid,
                    )
                )
            else:
                conversation = first(
                    db, "INSERT INTO conversations(course_id) VALUES(:c) RETURNING id", c=cid
                )["id"]
            result["conversation_id"] = conversation
            rows(
                db,
                "INSERT INTO turns(conversation_id,question,response) VALUES(:i,:q,CAST(:r AS jsonb))",
                i=conversation,
                q=q.question,
                r=encode(result),
            )
    return result


@router.post("/courses/{cid}/questions")
def ask(user: User, cid: int, q: Question) -> Row:
    return query(user, cid, q, True)


@router.post("/courses/{cid}/search")
def search(user: User, cid: int, q: Question) -> Row:
    return query(user, cid, q, False)


@router.get("/courses/{cid}/conversations")
def conversations(user: User, cid: int) -> list[Row]:
    with engine.begin() as db:
        course(db, user, cid)
        return rows(
            db,
            "SELECT DISTINCT ON (c.id) c.id,t.question FROM conversations c JOIN turns t ON c.id=t.conversation_id WHERE c.course_id=:c ORDER BY c.id DESC,t.id LIMIT 200",
            c=cid,
        )


@router.get("/conversations/{tid}")
def conversation(user: User, tid: int) -> list[Row]:
    with engine.begin() as db:
        need(
            first(
                db,
                "SELECT v.id FROM conversations v JOIN courses c ON c.id=v.course_id WHERE c.owner=:u AND v.id=:i",
                u=user,
                i=tid,
            )
        )
        return rows(db, "SELECT * FROM turns WHERE conversation_id=:i ORDER BY id", i=tid)
