"""Локальная загрузка русских примеров через API. Существующие курсы не изменяются."""

import argparse
import os
import time
from typing import Any

import httpx

API = "/api/v1"
CHAT = "01 Объявления.zip"
# Идентификаторы чата, преподавателя, сообщений и сроки зафиксированы в учебных экспортах.
SAMPLES = {
    "algorithms": (
        "8101",
        "user81",
        {
            "КТ-1": (2, "2026-12-24T18:00"),
            "Лабораторная работа 1": (5, "2026-12-27"),
            "КТ-2": (6, "2026-12-27T20:00"),
            "Экзамен": (7, "2027-01-11T10:00"),
        },
    ),
    "databases": (
        "8201",
        "user82",
        {
            "КТ-1": (2, "2026-12-25T17:00"),
            "Лабораторная работа 2": (5, "2026-12-28"),
            "КТ-2": (6, "2026-12-30T19:00"),
            "Экзамен": (7, "2027-01-13T12:00"),
        },
    ),
    "design": (
        "8301",
        "user83",
        {
            "КТ-1": (2, "2026-12-24T16:00"),
            "Макет": (5, "2026-12-26"),
            "КТ-2": (6, "2026-12-29T18:00"),
            "Экзамен": (7, "2027-01-15T11:00"),
        },
    ),
}


def local_url(base: str) -> httpx.URL:
    url = httpx.URL(base)
    if (
        url.scheme not in {"http", "https"}
        or url.host not in {"localhost", "127.0.0.1", "::1"}
        or url.userinfo
        or url.raw_path != b"/"
        or url.fragment
    ):
        raise ValueError("Для демо укажите локальный BASE_URL, например http://127.0.0.1:8080")
    return url


def wait_for_chat(client: httpx.Client, ids: dict[str, int]) -> int:
    end = time.monotonic() + 180
    while time.monotonic() < end:
        batch = client.get(f"{API}/imports/{ids['batch_id']}").raise_for_status().json()
        if batch["course_id"] != ids["course_id"] or not batch["completed"]:
            raise ValueError("Не удалось проверить учебную партию")
        item = next((i for i in batch["items"] if i["name"] == CHAT), None)
        if not item or item["state"] != "accepted" or item["job_state"] == "failed":
            raise ValueError("Не удалось обработать учебные объявления")
        if item["job_state"] == "succeeded":
            return int(item["source_id"])
        time.sleep(0.5)
    raise ValueError("Обработка объявлений заняла больше 3 минут. Проверьте очередь в «Импорте»")


def verified_claims(slug: str, source: int, tasks: list[dict[str, Any]]) -> list[int]:
    chat_id, author, deadlines = SAMPLES[slug]
    verified = []
    for title, (message, value) in deadlines.items():
        task = next((t for t in tasks if t["title"] == title), None)
        if not task or task["deadline"] is not None or task["version"] != 1:
            raise ValueError(f"Задание «{title}» отсутствует или уже изменено")
        claims = [
            c
            for c in task["claims"]
            if c["attribute"] == "deadline" and c["state"] == "pending" and c["value"] == value
        ]
        if len(claims) != 1 or not any(
            ev["source_id"] == source
            and ev["name"] == CHAT
            and ev["trusted"]
            and ev["current"]
            and ev["locator"].get("type") == "telegram"
            and ev["locator"].get("chat_id") == chat_id
            and ev["locator"].get("author_id") == author
            and ev["locator"].get("message_id") == message
            for ev in claims[0]["evidence"]
        ):
            raise ValueError(f"Не удалось сверить срок «{title}» с учебным объявлением")
        verified.append(claims[0]["id"])
    return verified


def run(client: httpx.Client, show_calendar: bool) -> None:
    health = client.get("/health/ready").raise_for_status().json()
    if health.get("demo") is not True or health.get("ok") is not True:
        raise ValueError("Нужен готовый локальный сервер с LM_DEMO=1")
    client.post(
        API + "/sessions", json={"login": "student", "password": "student-demo"}
    ).raise_for_status()
    me = client.get(API + "/me").raise_for_status().json()
    if me.get("demo") is not True or me.get("login") != "student":
        raise ValueError("Для примеров требуется учебный профиль student")
    for slug in SAMPLES:
        response = client.post(f"{API}/examples/{slug}/import").raise_for_status()
        ids = response.json()
        url = f"{API}/courses/{ids['course_id']}"
        course = client.get(url).raise_for_status().json()
        if course["owner"] != me["id"]:
            raise ValueError("Курс не принадлежит учебному профилю")
        name = course["name"]
        if response.headers.get("X-LectureMind-Created") != "1":
            print(f"«{name}» уже загружен, изменений нет.")
        elif not show_calendar:
            print(f"«{name}» передан на обработку. Проверьте сроки в разделе «Задания».")
        else:
            source = wait_for_chat(client, ids)
            tasks = client.get(url + "/assignments").raise_for_status().json()
            for claim in verified_claims(slug, source, tasks):
                client.post(
                    f"{API}/claims/{claim}/decisions",
                    json={
                        "version": 1,
                        "action": "confirm",
                        "reason": "Учебный показ календаря (--show-calendar)",
                    },
                ).raise_for_status()
            print(f"«{name}» загружен. В календарь добавлены четыре учебных срока.")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--show-calendar",
        action="store_true",
        help=(
            "Подтвердить по четыре проверенных срока только в созданных этим запуском учебных курсах"
        ),
    )
    args = parser.parse_args()
    try:
        url = local_url(os.getenv("BASE_URL", "http://127.0.0.1:8080"))
        with httpx.Client(
            base_url=url, timeout=30, trust_env=False, follow_redirects=False
        ) as client:
            run(client, args.show_calendar)
    except (ValueError, httpx.HTTPError, httpx.InvalidURL) as exc:
        parser.exit(1, f"Ошибка загрузки примеров. {exc}\n")


if __name__ == "__main__":
    main()
