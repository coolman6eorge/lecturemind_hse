"""Живой AT-008, AT-018, AT-022 и оценка синтетической речи."""

import hashlib
import platform
import random
import resource
import subprocess
import tempfile
import time
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

from .scoring import Row, speech_quality

FIX = Path("tests/fixtures")


def russian() -> tuple[str, bytes]:
    text = "К защите приложите отчёт о качестве и ссылку на репозиторий."
    with tempfile.TemporaryDirectory() as folder:
        root = Path(folder)
        if platform.system() == "Darwin":
            voice = "macOS Milena"
            audio = root / "voice.aiff"
            subprocess.run(["say", "-v", "Milena", "-o", str(audio), text], check=True, timeout=20)
        else:
            voice = "espeak-ng ru"
            audio = root / "voice.wav"
            subprocess.run(
                ["espeak-ng", "-v", "ru", "-w", str(audio), text], check=True, timeout=20
            )
        out = root / "track.mp4"
        subprocess.run(
            [
                "ffmpeg",
                "-v",
                "error",
                "-i",
                str(audio),
                "-af",
                "adelay=1200:all=1,apad=pad_dur=0.25",
                "-c:a",
                "aac",
                str(out),
            ],
            check=True,
            timeout=30,
        )
        return voice, out.read_bytes()


def batch(c: TestClient, url: str) -> Row:
    from .run import drain

    files = sorted((FIX / "batch/A").glob("*.mp4"))
    random.Random(42).shuffle(files)
    items = [{"name": p.name, "size": p.stat().st_size, "language": "en"} for p in files]
    batch = (
        c.post("imports", json={"course_id": int(url.split("/")[-1]), "items": items})
        .raise_for_status()
        .json()
    )
    path = f"imports/{batch['id']}"
    for item, p in zip(batch["items"], files, strict=True):
        c.put(
            path + f"/items/{item['id']}", files={"file": (p.name, p.read_bytes())}
        ).raise_for_status()
    c.post(path + "/complete").raise_for_status()
    start = time.monotonic()
    cpu = time.process_time()
    drain()
    elapsed = time.monotonic() - start
    process_seconds = time.process_time() - cpu
    out = c.get(path).raise_for_status().json()
    lessons = c.get(url + "/lessons").raise_for_status().json()
    data = c.get(url + "/sources").raise_for_status().json()
    days = [lesson["day"] for lesson in lessons]
    by_source = {sid: lesson["day"] for lesson in lessons for sid in lesson["source_ids"]}
    silent = [s["id"] for s in data if s["status"] == "NO_SPEECH"]
    voice = [s for s in data if s["status"] == "ready"]
    absent = sorted(by_source[s] for s in silent)
    fakes = sum(len(c.get(f"sources/{sid}/fragments").raise_for_status().json()) for sid in silent)
    duration = sum((s["duration_ms"] or 0) for s in data) / 1000
    peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return {
        "days": days,
        "no_speech": absent,
        "voice": len(voice),
        "false_segments": fakes,
        "succeeded": sum(i["job_state"] == "succeeded" for i in out["items"]),
        "seconds": round(elapsed, 3),
        "audio_seconds": duration,
        "seconds_per_minute": round(60 * elapsed / duration, 3) if duration else None,
        "cpu_seconds": round(process_seconds, 3),
        "process_peak_mib": round(peak / (1024**2 if platform.system() == "Darwin" else 1024), 1),
        "checks": {
            "chronology": len(days) == 13
            and days == sorted(days)
            and days[0] == "2026-09-08"
            and days[-1] == "2026-12-15",
            "segmentation": len(voice) == 11
            and absent == ["2026-11-24", "2026-12-12"]
            and fakes == 0,
        },
    }


def ask(c: TestClient, url: str, q: str, **filters: Any) -> Row:
    from .run import cites

    before = time.monotonic()
    result = c.post(url + "/questions", json={"question": q, **filters}).raise_for_status().json()
    elapsed = round((time.monotonic() - before) * 1000, 1)
    links = []
    for _, ref in cites(result):
        detail = c.get(f"fragments/{ref['fragment_id']}/context").raise_for_status().json()
        sid = ref["source_id"]
        media = c.get(f"sources/{sid}/content", headers={"Range": "bytes=0-31"})
        ok = (
            media.status_code == 206
            and len(media.content) == 32
            and detail["locator"] == ref["locator"]
            and ref["quote"] in detail["text"]
            and detail["source_id"] == sid
        )
        links.append({**ref, "open": ok})
    return {
        "question": q,
        "ms": elapsed,
        "filter": filters,
        "answer": result["answer"],
        "status": result["status"],
        "generated": result.get("generated", False),
        "conversation_id": result["conversation_id"],
        "links": links,
    }


def selected(c: TestClient, url: str) -> Row:
    lessons = {
        lesson["day"]: lesson for lesson in c.get(url + "/lessons").raise_for_status().json()
    }
    dates = ["2026-10-13", "2026-12-01"]
    pair = [lessons[d]["id"] for d in dates]
    sources = [lessons[d]["source_ids"][0] for d in dates]
    question = "Что показать и приложить для защиты?"
    both = ask(c, url, question, lesson_ids=pair)
    same = ask(c, url, question, lesson_ids=pair[:1], conversation_id=both["conversation_id"])
    fresh = ask(c, url, question, lesson_ids=pair[1:])

    def hits(row: Row, expected: list[int]) -> bool:
        return (
            row["status"] == "answered"
            and row["generated"]
            and {r["source_id"] for r in row["links"]} == set(expected)
            and all(r["open"] and r["locator"]["type"] == "video" for r in row["links"])
        )

    checks = {
        "pair": hits(both, sources)
        and "working search" in both["answer"].lower()
        and "repository" in both["answer"].lower(),
        "same_chat": hits(same, sources[:1])
        and "repository" not in same["answer"].lower()
        and "working search" in same["answer"].lower()
        and same["conversation_id"] == both["conversation_id"],
        "new_chat": hits(fresh, sources[1:])
        and "working search" not in fresh["answer"].lower()
        and "repository" in fresh["answer"].lower()
        and fresh["conversation_id"] != both["conversation_id"],
    }
    return {"checks": checks, "pair": both, "same_chat": same, "new_chat": fresh}


def audio(c: TestClient, url: str, data: bytes, name: str, language: str) -> Row:
    from .run import drain

    uploaded = (
        c.post(url + "/sources", params={"language": language}, files={"file": (name, data)})
        .raise_for_status()
        .json()
    )
    start = time.monotonic()
    drain()
    elapsed = round((time.monotonic() - start) * 1000, 1)
    parts = c.get(f"sources/{uploaded['source_id']}/fragments").raise_for_status().json()
    return {"sha256": hashlib.sha256(data).hexdigest(), "ms": elapsed, "segments": parts}


def experiment(c: TestClient) -> Row:
    from .run import course

    url = course(c, "Звук")
    spoken = audio(c, url, (FIX / "samples/06_speech_en.mp4").read_bytes(), "test.mp4", "en")
    answer = ask(c, url, "What is the test word?")
    silent = audio(c, url, (FIX / "samples/07_silence.mp4").read_bytes(), "silent.mp4", "en")
    voice, ru = russian()
    russian_audio = audio(c, url, ru, "speech.mp4", "ru")
    ru_score = speech_quality(
        russian_audio.pop("segments"), ["защите", "отчёт", "качестве", "репозиторий"], 1208
    )
    en_score = speech_quality(spoken.pop("segments"), ["pineapple"], 5358)
    silence_count = len(silent["segments"])
    ready = c.get(url + "/sources").raise_for_status().json()
    status = next(s["status"] for s in ready if s["name"] == "silent.mp4")
    checks = {
        "en": en_score["keywords"]["num"] == 1,
        "ru": ru_score["keywords"]["num"] >= 3,
        "silence": silence_count == 0 and status == "NO_SPEECH",
        "llm": answer["generated"] and "pineapple" in answer["answer"].lower(),
        "range": any(
            link["open"] and "pineapple" in link["quote"].lower() for link in answer["links"]
        ),
    }
    stream = course(c, "Семестр")
    semester = batch(c, stream)
    active = selected(c, stream)
    return {
        "checks": checks,
        "english": {**spoken, **en_score},
        "russian": {"voice": voice, **russian_audio, **ru_score},
        "silence": {"segments": silence_count, "status": status},
        "answer": answer,
        "AT-018": semester,
        "AT-022": active,
    }
