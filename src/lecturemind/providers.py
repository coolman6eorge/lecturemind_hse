"""Маршрутизация вызовов моделей без переключателей в пользовательском запросе."""

from collections.abc import Iterator
from pathlib import Path

from . import ai, openrouter, remote_media


def transcribe(
    path: Path, language: str | None, offset: int, cancelled: ai.Cancel
) -> Iterator[ai.Chunk]:
    # В базовом режиме ai.transcribe распознаёт тишину без загрузки модели.
    fn = (
        remote_media.transcribe
        if openrouter.settings().asr_provider == "openrouter"
        else ai.transcribe
    )
    return fn(path, language, offset, cancelled)


def embed(texts: list[str]) -> list[list[float]]:
    provider = openrouter.settings().embedding_provider
    if provider == "openrouter":
        return remote_media.embed(texts)
    if provider == "local":
        return ai.embed(texts)
    raise RuntimeError("Векторная модель отключена.")


def generate(question: str, excerpts: dict[str, str]) -> list[str]:
    provider = openrouter.settings().llm_provider
    if provider == "openrouter":
        return openrouter.generate(question, excerpts)
    if provider == "local":
        return ai.generate(question, excerpts)
    raise RuntimeError("Языковая модель отключена.")
