"""Рабочие переменные администратора никогда не включают внешние модели в тестах."""

import os

import pytest


@pytest.fixture(autouse=True)
def isolated_inference(monkeypatch):
    for name in list(os.environ):
        if name.startswith("OPENROUTER_") or name in {"LM_LLM_PROVIDER", "LM_LOCAL_MEDIA", "LM_AI"}:
            monkeypatch.delenv(name)
