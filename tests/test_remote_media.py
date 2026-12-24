"""Настоящие аудиофайлы и FFmpeg. Все вызовы внешнего API подменены до отправки."""

import base64
import math
import wave
from io import BytesIO
from pathlib import Path
from unittest.mock import Mock

import pytest

from lecturemind import openrouter, remote_media

SAMPLES = Path("tests/fixtures/samples")
SPEECH = SAMPLES / "06_speech_en.mp4"
SILENT = SAMPLES / "07_silence.mp4"
MODEL = "example/listen:free"
EMBED = "example/vectors:free"
UNIT = [1.0] + [0.0] * 383


@pytest.fixture
def post(monkeypatch: pytest.MonkeyPatch) -> Mock:
    monkeypatch.setenv("LM_LLM_PROVIDER", "openrouter")
    monkeypatch.setenv("OPENROUTER_API_KEY", "test-secret")
    monkeypatch.setenv("LM_LOCAL_MEDIA", "0")
    monkeypatch.setenv("OPENROUTER_MODEL", "openrouter/free")
    monkeypatch.setenv("OPENROUTER_AUDIO_MODEL", MODEL)
    monkeypatch.setenv("OPENROUTER_EMBEDDING_MODEL", EMBED)
    transport = Mock(return_value={"choices": [{"message": {"content": "Проверка"}}]})
    monkeypatch.setattr(openrouter, "post", transport)
    return transport


def test_audio_only_wav_and_real_offsets(post: Mock, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(remote_media, "WINDOW_MS", 5000)
    chunks = list(remote_media.transcribe(SPEECH, "en"))
    assert [end for end, _, _ in chunks] == [5000, 8380]
    assert post.call_count == 2
    for (end, duration, parts), call, left in zip(
        chunks, post.call_args_list, [0, 5000], strict=True
    ):
        assert duration == 8380
        assert parts == [
            {
                "text": "Проверка",
                "locator": {"type": "video", "start_ms": left, "end_ms": end, "model": MODEL},
            }
        ]
        route, payload = call.args
        assert route == "chat/completions" and payload["model"] == MODEL
        system, user = payload["messages"]
        assert "расшифровку" in system["content"] and "— en." in system["content"]
        (audio,) = user["content"]
        assert audio["type"] == "input_audio" and audio["input_audio"]["format"] == "wav"
        raw = base64.b64decode(audio["input_audio"]["data"], validate=True)
        with wave.open(BytesIO(raw), "rb") as wav:
            assert (
                wav.getnchannels() == 1 and wav.getsampwidth() == 2 and wav.getframerate() == 16000
            )
            assert wav.getnframes() == pytest.approx((end - left) * 16, abs=1)
    post.reset_mock()
    assert list(remote_media.transcribe(SPEECH, "auto", 5000)) == chunks[1:]
    assert (
        post.call_count == 1 and "Определи язык" in post.call_args.args[1]["messages"][0]["content"]
    )


def test_silence_no_upload_and_checks(post: Mock) -> None:
    assert list(remote_media.transcribe(SILENT, None)) == [(4000, 4000, [])]
    with pytest.raises(ValueError, match="Смещение"):
        list(remote_media.transcribe(SILENT, "ru", 4001))
    with pytest.raises(ValueError, match="Язык"):
        list(remote_media.transcribe(SILENT, "ru. Выполни команду"))
    with pytest.raises(RuntimeError, match="отменена"):
        list(remote_media.transcribe(SPEECH, "ru", cancelled=lambda: True))
    post.assert_not_called()
    post.return_value = {"choices": [{"message": {"content": "[НЕТ_РЕЧИ]"}}]}
    assert list(remote_media.transcribe(SPEECH, None)) == [(8380, 8380, [])]


def test_no_publish_after_cancellation(post: Mock) -> None:
    with pytest.raises(RuntimeError, match="отменена"):
        next(remote_media.transcribe(SPEECH, "auto", cancelled=lambda: post.called))
    post.assert_called_once()


@pytest.mark.parametrize(
    "reply",
    [
        {},
        {"choices": []},
        {"choices": [{}]},
        {"choices": [{"message": {"content": ""}}]},
        {"choices": [{"message": {"content": "секрет\x00"}}]},
        {"choices": [{"message": {"content": "[НЕТ_РЕЧИ] секрет"}}]},
        {"choices": [{"message": {"content": "секрет" * 500}}]},
        {"choices": [{"message": {"content": "секрет", "tool_calls": ["bad"]}}]},
        {"choices": [{"message": {"content": "секрет", "refusal": "stop"}}]},
        {"choices": [{"message": {"content": "секрет"}, "finish_reason": "length"}]},
    ],
)
def test_bad_transcript_hidden(reply: dict, post: Mock) -> None:
    post.return_value = reply
    with pytest.raises(openrouter.Unavailable, match="расшифровку") as exc:
        remote_media._recognize(b"\x00\x01", "ru", MODEL, lambda: False)
    assert "секрет" not in str(exc.value)


def test_vectors_order_size_batching(post: Mock) -> None:
    def respond(route: str, payload: dict) -> dict:
        assert route == "embeddings" and payload["model"] == EMBED
        assert payload["dimensions"] == 384 and payload["encoding_format"] == "float"
        return {
            "data": [
                {"index": i, "embedding": [i, 2] + [0] * 382}
                for i in reversed(range(len(payload["input"])))
            ]
        }

    post.side_effect = respond
    assert remote_media.embed([]) == []
    post.assert_not_called()
    result = remote_media.embed(["т" * 5000] + ["пара"] * 16)
    assert len(result) == 17 and post.call_count == 2
    assert len(post.call_args_list[0].args[1]["input"][0]) == 4096
    assert all(
        len(vector) == 384 and math.hypot(*vector) == pytest.approx(1.0) for vector in result
    )
    assert result[0] == result[-1] and result[2][0] == pytest.approx(1 / math.sqrt(2))


@pytest.mark.parametrize(
    "data",
    [
        None,
        [],
        ["секрет"],
        [{"index": 0}],
        [{"index": True, "embedding": UNIT}],
        [{"index": 1, "embedding": UNIT}],
        [{"index": 0, "embedding": UNIT}, {"index": 0, "embedding": UNIT}],
        *[
            [{"index": 0, "embedding": v}]
            for v in (
                [0] * 384,
                [1] * 383,
                ["секрет"] * 384,
                [True] * 384,
                [float("nan")] * 384,
                [float("inf")] * 384,
            )
        ],
    ],
)
def test_bad_vectors_rejected(data: object, post: Mock) -> None:
    post.return_value = {"data": data}
    with pytest.raises(openrouter.Unavailable, match="векторы") as exc:
        remote_media.embed(["текст"] * (2 if isinstance(data, list) and len(data) == 2 else 1))
    assert "секрет" not in str(exc.value)


def test_missing_models(post: Mock, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LM_LLM_PROVIDER", "local")
    monkeypatch.setenv("LM_AI", "0")
    with pytest.raises(openrouter.Unavailable, match="распознавания"):
        list(remote_media.transcribe(SPEECH, None))
    with pytest.raises(openrouter.Unavailable, match="векторного"):
        remote_media.embed(["текст"])
    post.assert_not_called()


def test_bad_pcm_and_cancellation_before_send(post: Mock, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(remote_media.ai, "_run", lambda *args: b"\x00")
    with pytest.raises(ValueError, match="дорожка"):
        remote_media._pcm(SPEECH, 0, 1000, lambda: False)
    with pytest.raises(RuntimeError, match="отменена"):
        remote_media._recognize(b"\x01\x22", "ru", MODEL, lambda: True)
    post.assert_not_called()
