"""Весовые файлы локального профиля. Запускается только командой make models."""

import argparse
import hashlib
import json
import os
import platform
import subprocess
import tarfile
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(os.getenv("LM_MODELS", ".models"))
BASE = "https://huggingface.co/"
ASR = BASE + "Systran/faster-whisper-small/resolve/536b0662742c02347bc0e980a01041f333bce120/"
EMBED = (
    BASE
    + "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2/resolve/e8f8c211226b894fcb81acc59f3b34ba3efd5f42/"
)
LLM = BASE + "Qwen/Qwen2.5-1.5B-Instruct-GGUF/resolve/91cad51170dc346986eccefdc2dd33a9da36ead9/"
WEIGHTS = {
    "asr/model.bin": (
        ASR + "model.bin",
        "3e305921506d8872816023e4c273e75d2419fb89b24da97b4fe7bce14170d671",
    ),
    "asr/config.json": (
        ASR + "config.json",
        "b55496ac7940a7ae47d2c01eab40edfd8701feec1229d9cce3b40014383fb828",
    ),
    "asr/tokenizer.json": (
        ASR + "tokenizer.json",
        "fb7b63191e9bb045082c79fd742a3106a12c99513ab30df4a0d47fa6cb6fd0ab",
    ),
    "asr/vocabulary.txt": (
        ASR + "vocabulary.txt",
        "34ce3fe1c5041027b3f8d42912270993f986dbc4bb34cf27f951e34a1e453913",
    ),
    "embed/model_qint8_arm64.onnx": (
        EMBED + "onnx/model_qint8_arm64.onnx",
        "783fea82d71a58179b830a4dbd2d58447e640609e98eedf9ffa12622d375a672",
    ),
    "embed/tokenizer.json": (
        EMBED + "tokenizer.json",
        "2c3387be76557bd40970cec13153b3bbf80407865484b209e655e5e4729076b8",
    ),
    "qwen.gguf": (
        LLM + "qwen2.5-1.5b-instruct-q4_k_m.gguf",
        "6a1a2eb6d15622bf3c96857206351ba97e1af16c30d7a74ee38970e434e9407e",
    ),
}

BINARIES = {
    "macos-arm64": "ec0f5a983c8b0cfc10d83c76a6ebc67e89435166277e249989d523ac35f570d9",
    "ubuntu-arm64": "38c5fed74471a2b975ef287207b1095357c6421fde93ff7c94d15e4a7d5a54ea",
    "ubuntu-x64": "d68fb2f855c5be352074749205b421c065183efab8853c2e6d629dc96b66d959",
}


def verified(path: Path, checksum: str) -> bool:
    if not path.is_file():
        return False
    sha = hashlib.sha256()
    with path.open("rb") as stream:
        while block := stream.read(2**20):
            sha.update(block)
    return sha.hexdigest() == checksum


def fetch(name: str, url: str, checksum: str, offline: bool) -> Path:
    target = ROOT / name
    if not verified(target, checksum):
        if offline:
            raise SystemExit(f"Нет проверенного файла {target}. Запустите make models")
        target.parent.mkdir(parents=True, exist_ok=True)
        temporary = target.with_suffix(target.suffix + ".part")
        subprocess.run(
            [
                "curl",
                "-q",
                "--proto",
                "=https",
                "--proto-redir",
                "=https",
                "--fail",
                "--location",
                "--silent",
                "--show-error",
                "--retry",
                "2",
                "--max-time",
                "1800",
                "-o",
                str(temporary),
                url,
            ],
            check=True,
        )
        if not verified(temporary, checksum):
            raise SystemExit(f"Ошибка SHA-256 {temporary}")
        temporary.replace(target)
    print(f"{target}: {target.stat().st_size} байт, SHA-256 совпадает")
    return target


def probe() -> None:
    """Проверяем реальные вызовы без PostgreSQL. Эталон используется только в проверке."""
    from lecturemind import ai

    samples = Path("tests/fixtures/samples")
    start = time.monotonic()
    spoken = list(ai.transcribe(samples / "06_speech_en.mp4", "en"))
    asr_ms = round((time.monotonic() - start) * 1000)
    silent = list(ai.transcribe(samples / "07_silence.mp4", None))
    question = "What is the test word?"
    refs = {f"s{i}": p for i, p in enumerate(spoken[0][2], 1)}
    excerpts = {k: v["text"] for k, v in refs.items()}
    start = time.monotonic()
    vectors = ai.embed([question, *excerpts.values()])
    embedding_ms = round((time.monotonic() - start) * 1000)
    similarity = {
        key: round(sum(a * b for a, b in zip(vectors[0], v, strict=True)), 4)
        for key, v in zip(excerpts, vectors[1:], strict=True)
    }
    start = time.monotonic()
    order = ai.generate(question, excerpts)
    llm_ms = round((time.monotonic() - start) * 1000)
    passed = (
        bool(order)
        and "pineapple" in excerpts[order[0]].lower()
        and len(vectors[0]) == 384
        and all(not row for _, _, row in silent)
        and len(silent) > 0
    )
    result = {
        "status": "PASS" if passed else "FAIL",
        "utc": datetime.now(timezone.utc).isoformat(),
        "adapter_sha256": hashlib.sha256(Path(ai.__file__).read_bytes()).hexdigest(),
        "platform": platform.platform(),
        "models": [ai.ASR_MODEL, ai.EMBED_MODEL, ai.LLM_MODEL],
        "prompt": ai.PROMPT,
        "speech": refs,
        "silent": silent,
        "cosine": similarity,
        "llm_order": order,
        "question": question,
        "asr_cold_ms": asr_ms,
        "embedding_cold_ms": embedding_ms,
        "llm_warm_ms": llm_ms,
    }
    out = Path("artifacts/ai-probe.json")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n")
    print(f"{result['status']} → {out}")
    if not passed:
        raise SystemExit(1)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--offline", action="store_true")
    parser.add_argument("--asr-only", action="store_true", help="Подготовить только Whisper")
    parser.add_argument(
        "--server", action="store_true", help="Скачать исполняемый llama.cpp для этой ОС"
    )
    parser.add_argument(
        "--probe", action="store_true", help="Проверить ASR, эмбеддинги и LLM на двух тестовых MP4"
    )
    args = parser.parse_args()
    if args.asr_only and (args.server or args.probe):
        parser.error("--asr-only нельзя совмещать с --server и --probe")
    for name, (url, checksum) in WEIGHTS.items():
        if args.asr_only and not name.startswith("asr/"):
            continue
        fetch(name, url, checksum, args.offline)
    if args.server:
        os_name = "macos" if platform.system() == "Darwin" else "ubuntu"
        arch = "arm64" if platform.machine() in ("arm64", "aarch64") else "x64"
        key = f"{os_name}-{arch}"
        if key not in BINARIES:
            raise SystemExit(f"Для {key} используйте профиль Compose")
        name = f"llama-b13628-bin-{key}.tar.gz"
        archive = fetch(
            name,
            "https://github.com/ggml-org/llama.cpp/releases/download/b13628/" + name,
            BINARIES[key],
            args.offline,
        )
        with tarfile.open(archive) as src:
            src.extractall(ROOT, filter="data")
    if args.probe:
        probe()


if __name__ == "__main__":
    main()
