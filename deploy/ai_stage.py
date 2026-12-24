"""Доставка пары образов ИИ после успешного выпуска основного сервиса того же SHA."""

from __future__ import annotations

import hashlib
import os
import re
import subprocess
import time
from contextlib import closing
from uuid import uuid4

import snapshot
import stage

CHECK = "lm-cd-ai-check"
STAGE = "lm-cd-ai-stage"
PORTS = {CHECK: 58086, STAGE: 58087}


def compose(pair: stage.Record, project: str, *args: str) -> str:
    stage.guard_local()
    version = pair["sha"]
    base = stage.config(pair)
    extra = stage.run("git", "show", f"{version}:compose.ai.yaml") + "\n"
    stage.ensure(
        hashlib.sha256(extra.encode()).hexdigest() == pair["extra_sha256"], "Изменён профиль ИИ"
    )
    config = base.with_suffix(".ai.yaml")
    config.write_text(extra)
    field = "tag" if project == CHECK else "ref"
    env = {
        k: v for k, v in os.environ.items() if not k.startswith(("LM_", "COMPOSE_", "OPENROUTER_"))
    }
    env.update(
        LM_PORT=str(PORTS[project]),
        LM_IMAGE=pair["ai"][field],
        LM_LLM_IMAGE=pair["llm"][field],
        LM_DEMO="1",
        COMPOSE_DISABLE_ENV_FILE="1",
    )
    return stage.run(
        "docker",
        "compose",
        "--project-directory",
        ".",
        "-p",
        project,
        "-f",
        str(base),
        "-f",
        str(config),
        *args,
        env=env,
    )


def probe(pair: stage.Record, project: str) -> None:
    port = PORTS[project]
    stage.smoke(pair, port)
    name = "06_speech_en.mp4"
    with closing(snapshot.login(port, pair)) as client:
        course = (
            client.post(
                "/api/v1/courses",
                json={"name": "Проверка ИИ " + uuid4().hex[:8], "semester": "2026"},
            )
            .raise_for_status()
            .json()
        )
        url = f"/api/v1/courses/{course['id']}"
        info = (
            client.post(
                url + "/sources?language=en",
                files={"file": (name, (snapshot.SAMPLES / name).read_bytes())},
            )
            .raise_for_status()
            .json()
        )
        for _ in range(120):
            job = client.get(info["url"]).raise_for_status().json()
            if job["state"] in {"succeeded", "failed", "cancelled"}:
                break
            time.sleep(1)
        stage.ensure(job["state"] == "succeeded", "Ошибка распознавания")
        result = (
            client.post(
                url + "/questions",
                json={"question": "What is the test word?", "mode": "hybrid"},
                timeout=75,
            )
            .raise_for_status()
            .json()
        )
        stage.ensure(
            result["generated"]
            and result["status"] == "answered"
            and "pineapple" in result["answer"].lower(),
            "Требуется ответ модели с контрольным словом",
        )
        citation = result["claims"][0]["citations"][0]
        locator = citation["locator"]
        stage.ensure(
            "pineapple" in citation["quote"].lower()
            and citation["name"] == name
            and locator["type"] == "video"
            and locator["end_ms"] > locator["start_ms"] >= 0,
            "Ошибка ссылки на видео",
        )
        stage.event(
            "ai_smoke",
            sha=pair["sha"],
            project=project,
            port=port,
            status="PASS",
            generated=result["generated"],
            answer=result["answer"],
            locator=locator,
        )


def launch(pair: stage.Record, project: str) -> None:
    if project == STAGE:
        for role in ("ai", "llm"):
            ref = pair[role]["ref"]
            stage.ensure(
                re.fullmatch(re.escape(stage.REPO + "-" + role) + r"@sha256:[0-9a-f]{64}", ref),
                "Ожидался локальный digest",
            )
            stage.run("docker", "pull", ref)
            stage.ensure(
                stage.info(ref) == (pair[role]["id"], pair["sha"]), "После загрузки изменился образ"
            )
    compose(pair, project, "up", "--no-build", "--wait", "--wait-timeout", "240")
    for service in ("api", "worker", "llm"):
        cid = compose(pair, project, "ps", "-q", service)
        actual = stage.run("docker", "inspect", "--format", "{{.Image}}", cid)
        role = "llm" if service == "llm" else "ai"
        stage.ensure(actual == pair[role]["id"], "Запущен неверный образ " + service)
    stage.event("ai_ready", project=project, **pair)
    probe(pair, project)


def prepare() -> stage.Record:
    current = stage.load("current")
    version = stage.sha()
    stage.ensure(
        current["sha"] == version and current["release"] == current["scan"] == "PASS",
        "Сначала требуется make cd-test на текущем SHA",
    )
    stage.ensure(not stage.run("git", "status", "--porcelain"), "Нужно чистое дерево")
    extra = stage.run("git", "show", f"{version}:compose.ai.yaml") + "\n"
    pair: stage.Record = {
        "sha": version,
        "compose_sha256": current["compose_sha256"],
        "extra_sha256": hashlib.sha256(extra.encode()).hexdigest(),
    }
    for role in ("ai", "llm"):
        tag = stage.build_archive(version, role)
        image, label = stage.info(tag)
        stage.ensure(label == version, "Некорректная метка SHA")
        pair[role] = {"sha": version, "tag": tag, "id": image, "role": role}
    stage.ensure(
        version == stage.sha() and not stage.run("git", "status", "--porcelain"),
        "Дерево изменено во время сборки",
    )
    try:
        launch(pair, CHECK)
    finally:
        compose(pair, CHECK, "down", "--timeout", "40")
    for role in ("ai", "llm"):
        report = stage.OUT / (version + "-" + role)
        rc = subprocess.run(
            ["sh", "deploy/scan.sh", pair[role]["id"], str(report)], timeout=900
        ).returncode
        pair[role]["scan"] = "PASS" if rc == 0 else "FAIL"
        stage.event("scan", sha=version, role=role, code=rc, status=pair[role]["scan"])
        stage.ensure(rc == 0, "Выпуск остановлен сканером")
    for role in ("ai", "llm"):
        stage.push(pair[role], "-" + role)
    return pair


def main() -> None:
    stage.guard_local()
    pair = prepare()
    try:
        launch(pair, STAGE)
    except Exception as exc:
        stage.event("ai_deploy", sha=pair["sha"], status="FAIL", error=type(exc).__name__)
        if (stage.STATE / "ai-current.json").exists():
            old = stage.load("ai-current")
            launch(old, STAGE)
            stage.event("ai_rollback", sha=old["sha"], status="PASS")
        else:
            compose(pair, STAGE, "down", "--timeout", "40")
        raise
    stage.save("ai-current", pair)
    stage.event("ai_deploy", sha=pair["sha"], status="PASS")


if __name__ == "__main__":
    main()
