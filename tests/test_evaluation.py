"""AT-017. Метрики и независимость синтетической выборки."""

from evaluations.scoring import (
    Row,
    datasets,
    deadlines,
    fraction,
    latency,
    speech_quality,
    summarize,
    supports,
)


def test_locked_split_and_annotation() -> None:
    dev: set[int] = set()
    hold: set[int] = set()
    ids = set()
    for data in datasets():
        (dev if data["split"] == "dev" else hold).add(data["chat"])
        assert len(data["sources"]) > 5
        for label in data["questions"]:
            assert label["id"] not in ids
            ids.add(label["id"])
            assert (not label["refs"]) == (label["status"] == "insufficient_evidence")
            for number, phrase in (label["refs"] | label.get("context", {})).items():
                assert phrase.casefold() in data["sources"][number].casefold()
    assert len(ids) == 40 and dev and hold and dev.isdisjoint(hold)


def test_zero_denominator_is_missing() -> None:
    assert fraction(0, 0)["rate"] is None
    assert summarize([])["links"]["rate"] is None
    assert latency([])["p95_ms"] is None
    assert deadlines(set(), set())["f1"]["rate"] is None


def test_strict_deadlines_and_false_video() -> None:
    exact = ("Курс", "Реферат", "deadline", "2026-03-19", "date")
    wrong = ("Курс", "Видео защиты", "deadline", "2026-03-19", "date")
    other = ("Иной курс", "Реферат", "deadline", "2026-03-19", "date")
    report = deadlines({exact, other}, {exact, wrong})
    assert report["tp"] == report["fp"] == report["fn"] == report["false_video"] == 1
    assert report["f1"]["rate"] == 0.5


def test_claim_supported_by_annotated_text() -> None:
    citation: Row = {"locator": {"message_id": 5}, "quote": "Режиссер согласовал спектакль."}
    assert supports(citation, "Режиссер согласовал спектакль.", {"5": "режиссёр"})
    assert not supports(citation, "Режиссер отменил спектакль.", {"5": "режиссёр"})
    assert not supports(citation, citation["quote"], {"6": "режиссёр"})


def test_semantics_separate_from_links() -> None:
    positive: Row = {
        "refs": ["1", "2"],
        "status": "conflict",
        "expected": "conflict",
        "text": ["1", "8", "3", "7", "5", "2"],
        "hybrid": ["2", "1"],
        "generated": True,
        "citations": [
            {"message": "1", "semantic": True, "opens": True},
            {"message": "2", "semantic": False, "opens": True},
        ],
        "ms": {"text": 8, "hybrid": 9, "question": 10},
    }
    metrics = summarize([positive])
    assert metrics["text_recall_at_5"]["rate"] == 0.5
    assert metrics["hybrid_recall_at_5"]["rate"] == metrics["links"]["rate"] == 1.0
    assert metrics["semantic"]["rate"] == 0.5 and metrics["conflicts"]["rate"] == 0.0


def test_speech_russian_and_timestamps() -> None:
    result = speech_quality(
        [{"text": "Пришлите отчет.", "locator": {"start_ms": 150}}], ["отчёт", "архив"], 220
    )
    assert result["keywords"]["rate"] == 0.5 and result["error_ms"] == 70
    assert speech_quality([], ["тест"], 0)["error_ms"] is None
