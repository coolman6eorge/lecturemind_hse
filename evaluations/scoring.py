"""Метрики на синтетической разметке. Нулевой знаменатель оставляем пустым."""

import hashlib
import json
import math
import re
from pathlib import Path
from typing import Any

Row = dict[str, Any]
Fact = tuple[str, str, str, str, str]
ROOT = Path(__file__).resolve().parent


def datasets() -> list[Row]:
    data = []
    for line in (ROOT / "dataset.sha256").read_text().splitlines():
        expected, name = line.split()
        raw = (ROOT / name).read_bytes()
        if hashlib.sha256(raw).hexdigest() != expected:
            raise ValueError(f"Изменилась версия разметки {name}")
        data.append(json.loads(raw))
    return data


def fraction(ok: int, total: int) -> Row:
    return {"num": ok, "den": total, "rate": round(ok / total, 6) if total else None}


def latency(values: list[float]) -> Row:
    ordered = sorted(values)

    def p(level: float) -> float | None:
        return round(ordered[math.ceil(level * len(values)) - 1], 2) if ordered else None

    return {"n": len(ordered), "p50_ms": p(0.5), "p95_ms": p(0.95)}


def deadlines(expected: set[Fact], predicted: set[Fact]) -> Row:
    tp = len(expected & predicted)
    fp = len(predicted - expected)
    fn = len(expected - predicted)
    return {
        "tp": tp,
        "fp": fp,
        "fn": fn,
        "precision": fraction(tp, tp + fp),
        "recall": fraction(tp, tp + fn),
        "f1": fraction(2 * tp, 2 * tp + fp + fn),
        "missed": sorted(expected - predicted),
        "extra": sorted(predicted - expected),
        "false_video": sum(t[1] == "Видео защиты" for t in predicted - expected),
    }


def normalized(text: str) -> str:
    return " ".join(re.findall(r"\w+", text.casefold().replace("ё", "е")))


def supports(citation: Row, claim: str, expected: Row) -> bool:
    """Сопоставляем цитату и утверждение с опорным выражением из разметки."""
    phrase = expected.get(str(citation["locator"]["message_id"]))
    return bool(
        phrase
        and normalized(phrase) in normalized(citation["quote"])
        and normalized(phrase) in normalized(claim)
        and claim in citation["quote"]
    )


def summarize(questions: list[Row]) -> Row:
    known = [q for q in questions if q["refs"]]
    unknown = [q for q in questions if not q["refs"]]
    conflicts = [q for q in questions if q["expected"] == "conflict"]
    citations = [r for q in questions for r in q["citations"]]

    def recall(method: str) -> Row:
        return fraction(
            sum(len(set(q["refs"]) & set(q[method][:5])) for q in known),
            sum(len(q["refs"]) for q in known),
        )

    def correct(q: Row) -> bool:
        supported = {c["message"] for c in q["citations"] if c["semantic"]}
        return q["status"] == q["expected"] and set(q["refs"]) <= supported

    return {
        "text_recall_at_5": recall("text"),
        "hybrid_recall_at_5": recall("hybrid"),
        "links": fraction(sum(c["opens"] for c in citations), len(citations)),
        "semantic": fraction(sum(c["semantic"] for c in citations), len(citations)),
        "refusals": fraction(sum(correct(q) for q in unknown), len(unknown)),
        "false_refusals": fraction(
            sum(q["status"] == "insufficient_evidence" for q in known), len(known)
        ),
        "conflicts": fraction(sum(correct(q) for q in conflicts), len(conflicts)),
        "covered": fraction(sum(correct(q) for q in known), len(known)),
        "generated": sum(q["generated"] for q in questions),
        "degraded": sum(q["status"] == "degraded" for q in questions),
        "latency": {
            key: latency([q["ms"][key] for q in questions])
            for key in ["text", "hybrid", "question"]
        },
    }


def speech_quality(parts: list[Row], keys: list[str], start_ms: int) -> Row:
    text = normalized(" ".join(part["text"] for part in parts)).split()
    matches = [p for p in parts if normalized(keys[0]) in normalized(p["text"]).split()]
    return {
        "keywords": fraction(sum(normalized(k) in text for k in keys), len(keys)),
        "expected_ms": start_ms,
        "error_ms": abs(matches[0]["locator"]["start_ms"] - start_ms) if matches else None,
        "actual": parts,
    }


def gates(holdout: Row, media: Row) -> dict[str, bool]:
    dates = holdout["dates"]
    metrics = holdout["metrics"]

    def meets(record: Row, min_rate: float) -> bool:
        return bool(record["den"] and record["num"] / record["den"] >= min_rate)

    return {
        "NFR-009": meets(dates["precision"], 0.90)
        and meets(dates["recall"], 0.85)
        and dates["false_video"] == 0,
        "NFR-010": meets(metrics["hybrid_recall_at_5"], 0.85),
        "NFR-011": meets(metrics["semantic"], 0.95) and meets(metrics["links"], 1),
        "NFR-012": meets(metrics["refusals"], 0.90),
        "NFR-013": media["checks"]["en"] and media["checks"]["ru"] and media["checks"]["silence"],
        "AT-008-api": media["checks"]["llm"] and media["checks"]["range"],
        "AT-018": all(media["AT-018"]["checks"].values()) and media["AT-018"]["succeeded"] == 13,
        "AT-022": all(media["AT-022"]["checks"].values()),
    }
