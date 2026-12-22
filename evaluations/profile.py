"""Латентность отдельных адаптеров без ввода-вывода PostgreSQL."""

import json
import platform
import subprocess
import tempfile
import time
from collections.abc import Callable
from datetime import datetime, timezone
from pathlib import Path

from lecturemind import ai

from .media import russian
from .scoring import Row, latency


def bench(fn: Callable[[], object]) -> Row:
    times = []
    for _ in range(6):
        start = time.monotonic()
        value = fn()
        if not value:
            raise RuntimeError("Пустой ответ модели при измерении задержки.")
        times.append(round(1000 * (time.monotonic() - start), 1))
    return {"first_process_ms": times[0], "warm_ms": times[1:], "quantiles": latency(times[1:])}


def main() -> None:
    with tempfile.TemporaryDirectory() as folder:
        voice, data = russian()
        ru = Path(folder) / "audio.mp4"
        ru.write_bytes(data)
        en = Path("tests/fixtures/samples/06_speech_en.mp4")
        report = {
            "utc": datetime.now(timezone.utc).isoformat(),
            "git": subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip(),
            "python": platform.python_version(),
            "host": platform.platform(),
            "voice": voice,
            "asr_en": bench(lambda: list(ai.transcribe(en, "en"))[0][2]),
            "asr_ru": bench(lambda: list(ai.transcribe(ru, "ru"))[0][2]),
            "embedding": bench(
                lambda: ai.embed(["К какому дню сдавать макет?", "Покажите макет до субботы."])
            ),
            "llm_ready": bench(
                lambda: ai.generate("What is the test word?", {"1": "The test word is pineapple"})
            ),
        }
        out = Path("artifacts/ai-profile.json")
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(report, indent=2) + "\n")
        print(out)


if __name__ == "__main__":
    main()
