"""Локальная поставка. Порты и имена адресуют только изолированный синтетический стенд."""

from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import httpx

REGISTRY = "127.0.0.1:55092"
REPO = REGISTRY + "/lecturemind"
REG_IMAGE = "registry:2.8.3@sha256:a3d8aaa63ed8681a604f1dea0aa03f100d5895b6a58ace528858a7b332415373"
STAGE = "lm-cd-stage"
CHECK = "lm-cd-check"
STATE = Path(".local/cd")
OUT = Path("artifacts/cd")
Record = dict[str, Any]


def ensure(ok: object, reason: str) -> None:
    if not ok:
        raise RuntimeError(reason)


def run(*cmd: str, env: dict[str, str] | None = None, limit: int = 480) -> str:
    process = subprocess.run(cmd, env=env, timeout=limit, check=True, stdout=subprocess.PIPE)
    return process.stdout.decode().strip()


def event(action: str, **fields: Any) -> None:
    OUT.mkdir(exist_ok=True, parents=True)
    data = {"utc": datetime.now(timezone.utc).isoformat(), "action": action, **fields}
    line = json.dumps(data, ensure_ascii=False)
    print(line, flush=True)
    with (OUT / "events.jsonl").open("a") as stream:
        stream.write(line + "\n")


def sha() -> str:
    return run("git", "rev-parse", "HEAD")


def save(name: str, record: Record) -> None:
    STATE.mkdir(parents=True, exist_ok=True)
    path = STATE / f"{name}.json"
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(record, indent=2, ensure_ascii=False) + "\n")
    tmp.replace(path)


def load(name: str) -> Record:
    return json.loads((STATE / f"{name}.json").read_text())


def guard_local() -> None:
    host = os.getenv("DOCKER_HOST") or run(
        "docker", "context", "inspect", "--format", "{{.Endpoints.docker.Host}}"
    )
    ensure(host.startswith("unix://"), "Для опыта нужен локальный Docker через Unix socket")
    ensure(not os.getenv("DOCKER_TLS_VERIFY"), "Удалённый Docker запрещён")


def registry() -> None:
    guard_local()
    name = "lm-cd-registry"
    if run("docker", "ps", "-aq", "--filter", f"name=^/{name}$"):
        meta = json.loads(run("docker", "inspect", name))[0]
        ports = meta["HostConfig"]["PortBindings"]
        ensure(
            meta["Config"]["Image"] == REG_IMAGE
            and meta["Config"]["Labels"].get("org.lecturemind.scope") == "cd-only"
            and ports == {"5000/tcp": [{"HostIp": "127.0.0.1", "HostPort": "55092"}]},
            "Конфликт имён реестра",
        )
        if not meta["State"]["Running"]:
            run("docker", "start", name)
    else:
        run(
            "docker",
            "run",
            "-d",
            "--name",
            name,
            "-p",
            REGISTRY + ":5000",
            "--label",
            "org.lecturemind.scope=cd-only",
            "-v",
            "lm-cd-registry:/var/lib/registry",
            REG_IMAGE,
        )
    for _ in range(20):
        try:
            if httpx.get(f"http://{REGISTRY}/v2/", trust_env=False, timeout=1).status_code == 200:
                return
        except httpx.TransportError:
            time.sleep(0.5)
    raise RuntimeError("Локальный реестр недоступен")


def config(record: Record) -> Path:
    version = record["sha"]
    ensure(re.fullmatch("[a-f0-9]{40}", version), "Требуется полный SHA")
    value = run("git", "show", f"{version}:compose.yaml") + "\n"
    ensure(
        hashlib.sha256(value.encode()).hexdigest() == record["compose_sha256"],
        "Изменилась конфигурация",
    )
    STATE.mkdir(parents=True, exist_ok=True)
    path = STATE / f"{version}.yaml"
    path.write_text(value)
    return path


def compose(
    record: Record, project: str, port: int, *args: str
) -> tuple[list[str], dict[str, str]]:
    guard_local()
    ensure(
        project in {CHECK, STAGE} or re.fullmatch(r"lm-restore-[a-f0-9]{10}", project),
        "За пределами тестового проекта",
    )
    env = {
        k: v for k, v in os.environ.items() if not k.startswith(("LM_", "COMPOSE_", "OPENROUTER_"))
    }
    env.update(
        LM_PORT=str(port),
        LM_IMAGE=str(record.get("ref", record["tag"])),
        LM_DEMO="1",
        LM_AI="0",
        COMPOSE_DISABLE_ENV_FILE="1",
    )
    return ["docker", "compose", "-p", project, "-f", str(config(record)), *args], env


def dc(record: Record, project: str, port: int, *args: str) -> str:
    cmd, env = compose(record, project, port, *args)
    return run(*cmd, env=env)


def info(image: str) -> tuple[str, str]:
    obj = json.loads(run("docker", "image", "inspect", image))[0]
    return obj["Id"], obj["Config"]["Labels"]["org.opencontainers.image.revision"]


def smoke(record: Record, port: int, fail: bool = False) -> None:
    env = dict(os.environ, BASE_URL=f"http://127.0.0.1:{port}", EXPECT_VERSION=record["sha"])
    result = run(sys.executable, "scripts/smoke.py", env=env, limit=120)
    event("smoke", sha=record["sha"], port=port, output=result)
    if fail:
        response = httpx.get(
            f"http://127.0.0.1:{port}/health/invalid-rollback-probe", timeout=10, trust_env=False
        )
        ensure(response.status_code == 404, "Инъекция не воспроизвела ошибку")
        event(
            "negative_smoke",
            sha=record["sha"],
            endpoint=response.request.url.path,
            http_status=response.status_code,
        )
        try:
            response.raise_for_status()
        except httpx.HTTPStatusError as failure:
            raise ProbeError(
                "Контрольная проверка несуществующего адреса получила 404"
            ) from failure


class ProbeError(RuntimeError):
    """Только ожидаемая отрицательная проверка задания поставки."""


def launch(record: Record, project: str, port: int, fail: bool = False) -> None:
    start = time.monotonic()
    if project != CHECK:
        ref = record["ref"]
        ensure(
            re.fullmatch(re.escape(REPO) + r"@sha256:[0-9a-f]{64}", ref),
            "Разрешён только локальный digest",
        )
        run("docker", "pull", ref)
        ensure(info(ref) == (record["id"], record["sha"]), "После загрузки изменился image ID")
    dc(record, project, port, "config", "-q")
    dc(record, project, port, "up", "--no-build", "--wait", "--wait-timeout", "240")
    for role in ["api", "worker"]:
        container = dc(record, project, port, "ps", "-q", role)
        actual = run("docker", "inspect", "--format", "{{.Image}}", container)
        ensure(actual == record["id"], f"Запущен неверный образ {role}")
    event("ready", project=project, elapsed=round(time.monotonic() - start, 3), **record)
    smoke(record, port, fail)


def push(record: Record, suffix: str = "") -> None:
    ensure(suffix in ("", "-ai", "-llm"), "Неизвестный образ")
    registry()
    name = REPO + suffix + ":" + record["sha"]
    run("docker", "tag", record["id"], name)
    push_log = run("docker", "push", name)
    match = re.search(r"digest: (sha256:[0-9a-f]{64})", push_log)
    if match is None:
        raise RuntimeError("Реестр не выдал digest")
    record["ref"] = REPO + suffix + "@" + match[1]
    event("registry", **record)


def prepare(image: str, version: str, rehearsal: bool = False) -> Record:
    image_id, label = info(image)
    ensure(label == version, "Некорректная метка ревизии")
    content = run("git", "show", f"{version}:compose.yaml") + "\n"
    record = {
        "sha": version,
        "id": image_id,
        "tag": image,
        "compose_sha256": hashlib.sha256(content.encode()).hexdigest(),
        "release": "BLOCKED" if rehearsal else "PASS",
    }
    try:
        launch(record, CHECK, 58083)
    finally:
        dc(record, CHECK, 58083, "down", "--timeout", "40")
    scan = OUT / version
    rc = subprocess.run(["sh", "deploy/scan.sh", image_id, str(scan)], timeout=900).returncode
    record["scan"] = "PASS" if rc == 0 else "FAIL"
    event("scan", sha=version, status=record["scan"], code=rc)
    if rc != 0 and not rehearsal:
        raise RuntimeError("Проверка образа не прошла, выпуск остановлен")
    push(record)
    save(version, record)
    return record


def build_archive(version: str, role: str = "candidate") -> str:
    guard_local()
    ensure(role in {"candidate", "ai", "llm"}, "Неизвестная роль")
    OUT.mkdir(parents=True, exist_ok=True)
    image = f"lecturemind:{role}-{version}"
    suffix = "" if role == "candidate" else "-" + role
    flags = {
        "candidate": [],
        "ai": ["--build-arg", "PROFILE=ai"],
        "llm": ["-f", "deploy/Dockerfile.llm"],
    }[role]
    files = (
        ["deploy/Dockerfile.llm"]
        if role == "llm"
        else [
            ".dockerignore",
            "Dockerfile",
            "requirements.txt",
            "requirements-ai.txt",
            "src",
            "migrations",
            "alembic.ini",
            "web",
        ]
    )
    with (
        tempfile.TemporaryFile() as archive,
        (OUT / f"build-{version}{suffix}.txt").open("wb") as stream,
    ):
        subprocess.run(
            ["git", "archive", version, *files],
            stdout=archive,
            check=True,
            timeout=60,
        )
        archive.seek(0)
        subprocess.run(
            [
                "docker",
                "build",
                "--provenance=false",
                "--progress=plain",
                "--build-arg",
                f"VERSION={version}",
                *flags,
                "--tag",
                image,
                "-",
            ],
            stdin=archive,
            stdout=stream,
            stderr=subprocess.STDOUT,
            check=True,
            timeout=1500,
        )
    return image


def build(rehearsal: bool) -> Record:
    version = sha()
    ensure(not run("git", "status", "--porcelain"), "Сначала зафиксируйте проверяемые изменения")
    image = build_archive(version)
    ensure(
        sha() == version and not run("git", "status", "--porcelain"),
        "Код изменился за время сборки",
    )
    return prepare(image, version, rehearsal)


def deploy(record: Record, fail: bool = False) -> None:
    old = load("current") if (STATE / "current.json").exists() else None
    try:
        launch(record, STAGE, 58084, fail)
    except Exception as exc:
        event("deploy", sha=record["sha"], status="FAIL", error=type(exc).__name__, expected=fail)
        if old is not None:
            launch(old, STAGE, 58084)
            event("rollback", status="PASS", restored=old["ref"])
        raise
    if old is not None and old["sha"] != record["sha"]:
        save("previous", old)
    save("current", record)
    event("deploy", sha=record["sha"], status="PASS", release=record["release"])


def rollback() -> None:
    current = load("current")
    old = load("previous")
    ensure(
        current["id"] != old["id"] and current["sha"] != old["sha"], "Нужны два проверенных образа"
    )
    ensure(current["sha"] == sha(), "Для повтора нужна текущая ревизия стенда")
    deploy(old)
    try:
        deploy(current, True)
    except ProbeError:
        ensure(load("current") == old, "Откат не подтверждён")
    else:
        raise RuntimeError("Отрицательная проверка неожиданно прошла")
    deploy(current)


def main(action: str) -> None:
    guard_local()
    if action == "build":
        build(False)
    elif action == "deploy":
        record = load(sha())
        ensure(record["release"] == "PASS" and record["scan"] == "PASS", "Нет разрешённого образа")
        deploy(record)
    elif action == "rehearse":
        deploy(build(True))
    elif action == "rollback":
        rollback()
    elif action == "baseline":
        previous = os.environ["LM_PREVIOUS_IMAGE"]
        _, version = info(previous)
        ensure(
            version in run("git", "rev-list", "HEAD").splitlines()[1:],
            "Нужен проверенный предок HEAD",
        )
        deploy(prepare(previous, version, True))
    else:
        raise ValueError("Неизвестный шаг")


if __name__ == "__main__":
    main(sys.argv[1])
