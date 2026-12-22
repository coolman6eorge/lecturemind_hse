"""US-004/007/008. Реальный FFmpeg и явные имитации только для границ моделей."""

import json
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import httpx
import numpy as np
import pytest

from lecturemind import ai


@pytest.fixture
def profile(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    monkeypatch.setenv("LM_AI", "1")
    monkeypatch.setenv("LM_MODELS", str(tmp_path))
    monkeypatch.setenv("LM_LLM_URL", "http://127.0.0.1:18082")
    return tmp_path


def media(folder: Path, lavfi: str) -> Path:
    path = folder / "lecture.mp4"
    subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            lavfi,
            "-t",
            "2",
            "-c:v",
            "mpeg4",
            str(path),
        ],
        check=True,
    )
    return path


def test_silence_resumes_from_checkpoint(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("LM_AI", raising=False)
    monkeypatch.setattr(ai, "CHUNK_MS", 1000)
    path = media(tmp_path, "anullsrc")
    assert list(ai.transcribe(path, None)) == [(1000, 2000, []), (2000, 2000, [])]
    assert list(ai.transcribe(path, None, 1000)) == [(2000, 2000, [])]
    with pytest.raises(ValueError, match="Смещение"):
        list(ai.transcribe(path, None, -1))


def test_video_only(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="Нет звуковой"):
        ai.duration_ms(media(tmp_path, "color=c=red:size=160x90"))


def test_invalid_and_cancelled(tmp_path: Path) -> None:
    path = tmp_path / "invalid.mp4"
    path.write_bytes(b"not media")
    with pytest.raises(ValueError, match="Повреждённая"):
        ai.duration_ms(path)
    with pytest.raises(RuntimeError, match="отменена"):
        ai.duration_ms(path, lambda: True)
    with pytest.raises(RuntimeError, match="Превышено"):
        ai._run([sys.executable, "-c", "import time; time.sleep(2)"], lambda: False, 0.3)
    with pytest.raises(RuntimeError, match="недоступны"):
        ai._run([str(tmp_path / "missing")], lambda: False, 1)


def test_asr_disabled_and_missing_weights(profile: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    path = media(profile, "sine=frequency=340")
    with pytest.raises(RuntimeError, match="весов"):
        list(ai.transcribe(path, "en"))
    monkeypatch.setenv("LM_AI", "0")
    with pytest.raises(RuntimeError, match="отключены"):
        list(ai.transcribe(path, "en"))


def test_word_timing_and_overlap(profile: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    words = [
        SimpleNamespace(start=a, end=b, word=w)
        for a, b, w in [(0.01, 0.5, " Начало."), (0.96, 1.08, " Середина"), (1.23, 1.5, " пары.")]
    ]
    segment = SimpleNamespace(words=words, no_speech_prob=0.25, avg_logprob=-0.05)
    model = Mock(supported_languages=["ru"])
    model.transcribe.return_value = ([segment], None)
    (profile / "asr").mkdir()
    (profile / "asr/model.bin").touch()
    fake = Mock()
    fake.WhisperModel.return_value = model
    monkeypatch.setattr(ai, "import_module", lambda _: fake)
    monkeypatch.setattr(ai, "CHUNK_MS", 1000)
    path = media(profile, "sine")
    chunks = list(ai.transcribe(path, "auto"))
    assert [c[2][0]["text"] for c in chunks] == ["Начало.", "Середина пары."]
    assert chunks[1][2][0]["locator"]["start_ms"] == 1000
    assert chunks[1][2][0]["locator"]["end_ms"] == 1500
    with pytest.raises(ValueError, match="Язык"):
        list(ai.transcribe(path, "invalid"))
    with pytest.raises(RuntimeError, match="прервано"):
        list(ai._windows(model, np.zeros(100), "ru", lambda: True))
    ai._load_asr.cache_clear()


def test_masked_pooling_and_corrupt_vector(profile: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    module = Mock()
    session = module.InferenceSession.return_value
    tokenizer = module.Tokenizer.from_file.return_value
    monkeypatch.setattr(ai, "import_module", lambda _: module)
    tokenizer.encode_batch.return_value = [
        SimpleNamespace(ids=[1, 0], attention_mask=[1, 0], type_ids=[0, 0])
    ]
    states = np.ones((1, 2, 384))
    states[0, 1, :] = -1
    session.run.return_value = [states]
    value = ai.embed(["проверка"])[0]
    assert len(value) == 384 and np.linalg.norm(value) == pytest.approx(1)
    session.run.return_value = [np.zeros_like(states)]
    with pytest.raises(RuntimeError, match="индекс"):
        ai.embed(["пример"])
    assert ai.embed([]) == []
    ai._load_embed.cache_clear()


@pytest.mark.parametrize(
    "invalid",
    [
        "[]",
        '{"ids":[true]}',
        '{"ids":[1,1]}',
        '{"ids":[2]}',
        '{"ids":[0]}',
        '{"ids":[1],"text":"лишнее"}',
        '{"ids":["1"]}',
        "{}",
        "не JSON",
    ],
)
def test_untrusted_model_output(invalid: str) -> None:
    with pytest.raises(ValueError):
        ai._selection(invalid, ["allowed"])


@pytest.mark.parametrize(
    "url",
    [
        "https://example.org",
        "http://127.0.0.1@foreign.test",
        "http://llm/injected",
        "http://llm:8080?url=http://localhost",
    ],
)
def test_private_endpoint(monkeypatch: pytest.MonkeyPatch, url: str) -> None:
    monkeypatch.setenv("LM_LLM_URL", url)
    with pytest.raises(RuntimeError, match="локальный"):
        ai._endpoint()


def test_selection_and_failure(profile: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    url = ai._endpoint()
    req = httpx.Request("POST", url)
    post = Mock(
        return_value=httpx.Response(
            200, request=req, json={"choices": [{"message": {"content": '{"ids":[2,1]}'}}]}
        )
    )
    monkeypatch.setattr(httpx.Client, "post", post)
    refs = {"alpha": "Текст", "beta": "Срок"}
    assert ai.generate("Когда?", refs) == ["beta", "alpha"]
    assert ai.generate("Что?", {}) == []
    payload = post.call_args.kwargs["json"]
    assert payload["max_tokens"] == 96
    assert json.loads(payload["messages"][1]["content"])["sources"][0]["id"] == 1
    assert "alpha" not in str(payload)
    post.return_value = httpx.Response(
        200, request=req, json={"choices": [{"message": {"tool_calls": ["shell"]}}]}
    )
    with pytest.raises(RuntimeError, match="проверить"):
        ai.generate("Когда?", refs)
    post.side_effect = httpx.ReadTimeout("timeout")
    with pytest.raises(RuntimeError, match="проверить"):
        ai.generate("Когда?", refs)
    with pytest.raises(RuntimeError, match="контекста"):
        ai._payload("тест", {str(i): "я" * 300 for i in range(8)})
