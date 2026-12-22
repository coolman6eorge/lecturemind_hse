"""Два сквозных сценария через настоящий браузер. Данные исключительно синтетические."""

import json
import os
import sys
from pathlib import Path
from urllib.parse import urlparse
from uuid import uuid4

from playwright.sync_api import expect, sync_playwright

base = os.getenv("BASE_URL", "http://127.0.0.1:8080")
assert urlparse(base).hostname in ("localhost", "127.0.0.1")
full = "--full" in sys.argv
record = "--record" in sys.argv
out = Path(os.getenv("BROWSER_OUT", "artifacts/browser"))
out.mkdir(parents=True, exist_ok=True)
samples = sorted(Path("tests/fixtures/samples").glob("*"))
batch = Path("tests/fixtures/batch")
chrome = Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome")
errors = []
checks = []


def check(name, condition):
    if not condition:
        raise AssertionError(name)
    print("PASS", name, flush=True)
    checks.append(name)


def delay(seconds=1):
    if record:
        page.wait_for_timeout(seconds * 1000)


def button(label):
    return page.get_by_role("button", name=label, exact=True).first


def nav(name):
    page.locator("aside").get_by_role("button", name=name, exact=True).click()
    expect(page.locator("main h1").first).to_have_text(name)
    delay(0.8)


def snap(name):
    page.wait_for_timeout(240)
    check("Вёрстка " + name, page.evaluate("document.documentElement.scrollWidth <= innerWidth+1"))
    page.screenshot(path=out / (name + ".png"))
    delay(2)


def get(path):
    resp = page.request.get(base + "/api/v1/" + path)
    assert resp.ok, (path, resp.status)
    return resp.json()


def upload(paths):
    nav("Занятия")
    page.locator("#files").set_input_files(paths)
    button("Загрузить").wait_for()
    if any(p.suffix == ".mp4" for p in paths):
        # Историческая регрессия AT-008 использует англоязычную дорожку.
        page.get_by_label("Язык записи").select_option("en")
    if len(paths) >= 13:
        snap("preview")
    with page.expect_response(lambda r: r.url.endswith("/complete"), timeout=120000) as sent:
        button("Загрузить").click()
    result = sent.value.json()
    check(
        f"Приём {len(paths)} файлов",
        len(result["items"]) == len(paths) and all(t["source_id"] for t in result["items"]),
    )
    for _ in range(600):
        state = get("imports/" + str(result["id"]))
        if all(i["job_state"] == "succeeded" for i in state["items"]):
            break
        if any(i["job_state"] == "failed" for i in state["items"]):
            raise AssertionError([(i["name"], i["error"]) for i in state["items"]])
        page.wait_for_timeout(500)
    else:
        raise TimeoutError("Не завершилась обработка")
    page.reload()
    expect(page.locator("main h1").first).to_have_text("Занятия")
    return state


def ask(text):
    box = page.get_by_label("Ваш вопрос")
    box.fill(text)
    delay(1.3)
    with page.expect_response(lambda r: r.url.endswith("/questions"), timeout=90000) as waiting:
        button("Отправить").click()
    data = waiting.value.json()
    expect(page.locator(".answer").first.locator(".bubble")).to_have_text(text, timeout=10000)
    delay(1)
    return data


with sync_playwright() as pw:
    browser = pw.chromium.launch(executable_path=chrome if chrome.exists() else None)
    screen = {"width": 1440, "height": 900}
    ctx = browser.new_context(
        viewport=screen,
        locale="ru-RU",
        record_video_dir="tmp/record" if record else None,
        record_video_size=screen if record else None,
    )
    page = ctx.new_page()
    page.set_default_timeout(12000)
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.on("console", lambda e: errors.append(e.text[:140]) if e.type == "error" else None)
    page.on(
        "response",
        lambda r: errors.append(str(r.status) + " " + r.url) if r.status >= 400 else None,
    )
    try:
        version = page.request.get(base + "/health/ready").json()
        check("Демо-профиль", version["demo"])
        page.goto(base)
        page.get_by_label("Логин").fill("student")
        page.get_by_label("Пароль").fill("student-demo")
        page.keyboard.press("Enter")
        button("Новый курс").click()
        name = "Промышленное программирование"
        page.get_by_label("Название курса").fill(name)
        page.get_by_label("Семестр").fill("Осень 2026 · " + uuid4().hex[:5])
        page.locator("dialog").get_by_role("button", name="Создать курс").click()
        expect(page.get_by_role("heading", name=name)).to_be_visible()
        page.wait_for_url("**/#*/**")
        cid = page.url.split("#")[1].split("/")[0]
        if full:
            data = upload(sorted((batch / "A").glob("*.mp4"), reverse=True))
            check(
                "AT-018",
                len(get(f"courses/{cid}/lessons")) == 13
                and sum(i["status"] == "NO_SPEECH" for i in data["items"]) == 2,
            )
            upload(sorted((batch / "B").glob("*")))
            expect(page.locator(".lesson")).to_have_count(15)
            page.locator(".lesson").filter(has_text="15:00:00").scroll_into_view_if_needed()
            snap("lessons")
            for index, lesson in enumerate(get(f"courses/{cid}/lessons")):
                if (lesson["day"], lesson["clock"]) in {
                    ("2026-10-13", "19:39:07"),
                    ("2026-12-01", "19:39:03"),
                }:
                    page.locator(".lesson").nth(index).locator("input").check()
            nav("Вопросы")
            result = ask("Что показать и приложить для защиты?")
            check(
                "AT-022",
                "search" in result["answer"].lower() and "repository" in result["answer"].lower(),
            )
            snap("pair")
            opened = set()
            for i, c in enumerate(result["claims"]):
                if c["citations"][0]["locator"]["type"] == "video":
                    opened.add(c["citations"][0]["source_id"])
                    page.locator(".answer button[data-fragment]").nth(i).click()
                    expect(page.locator("video")).to_be_visible()
                    page.wait_for_function(
                        "document.querySelector('video').currentTime>0", timeout=6000
                    )
                    start = page.locator("video").evaluate("v => v.currentTime")
                    page.locator("video").evaluate("v => {v.muted=true; return v.play()}")
                    page.wait_for_function(
                        "before => document.querySelector('video').currentTime > before + 0.1",
                        arg=start,
                        timeout=6000,
                    )
                    delay(1)
                    snap(f"video-{i}")
                    button("Закрыть").click()
            check("Открыты обе записи", len(opened) == 2)
        upload([samples[0], samples[4]] + ([samples[5]] if full else []))
        nav("Материалы")
        page.locator(".filename").filter(has_text="01_telegram").first.click()
        button("Доверять · user1").click()
        page.get_by_text("Доверенный автор", exact=True).first.wait_for()
        button("Закрыть").click()
        nav("Задания")
        task = page.locator('[data-task="КТ-4"]')
        task.locator(".fact").filter(has_text="15.12.2026").get_by_role(
            "button", name="Подтвердить"
        ).first.click()
        expect(task.get_by_text("Подтверждено", exact=True).first).to_be_visible()
        nav("Вопросы")
        answer = ask("До какого числа сдавать видео?")
        check(
            "AT-010",
            "Точный срок видео" in answer["answer"]
            and answer["claims"][0]["citations"][0]["locator"]["message_id"] == 104,
        )
        snap("answer")
        page.locator(".answer button[data-fragment]").first.click()
        page.locator("dialog").get_by_text(
            "Видео защиты проекта можно", exact=False
        ).first.wait_for()
        snap("message")
        button("Закрыть").click()
        delivery = ask("Как отправить видео защиты?")
        check(
            "Канал сдачи",
            "личные сообщения" in delivery["answer"]
            and delivery["claims"][0]["citations"][0]["locator"]["message_id"] == 104,
        )
        requirements = ask("Что требуется для КТ-4?")
        check(
            "Состав КТ",
            "протокол испытаний" in requirements["answer"]
            and requirements["claims"][0]["citations"][0]["locator"]["page"] == 2,
        )
        snap("requirements")
        answer = ask("Как называется учебный стенд?")
        check("AT-007", "Зелёный маяк" in answer["answer"])
        page.locator(".answer button[data-fragment]").first.click()
        expect(page.locator("iframe")).to_have_attribute(
            "src", __import__("re").compile("#page=2$")
        )
        snap("pdf")
        button("Закрыть").click()
        if full:
            answer = ask("What is the test word?")
            check("AT-008", answer["generated"] and "pineapple" in answer["answer"].lower())
            page.locator(".answer button[data-fragment]").first.click()
            start = answer["claims"][0]["citations"][0]["locator"]["start_ms"] / 1000
            page.wait_for_function(
                "x=>document.querySelector('video').currentTime>=x-0.1", arg=start, timeout=10000
            )
            snap("player")
            button("Закрыть").click()
        upload([samples[1]])
        nav("Задания")
        task.scroll_into_view_if_needed()
        snap("change")
        task.get_by_role("button", name="Принять изменение").first.click()
        expect(task.get_by_text("Подтверждено", exact=True).first).to_be_visible()
        task.get_by_role("button", name="История решений").click()
        expect(task.get_by_text("2026-12-15 →", exact=False)).to_be_visible()
        check("AT-005", any(d["deadline"] == "2026-12-18" for d in get(f"courses/{cid}/calendar")))
        snap("history")
        nav("Обзор")
        button("Весь семестр").click()
        snap("overview")
        page.set_viewport_size({"width": 390, "height": 844})
        snap("mobile")
        nav("Вопросы")
        page.get_by_label("Режим поиска").select_option("text")
        result = ask("Как называется учебный стенд?")
        check("Ограниченный режим", result["status"] == "degraded")
        snap("mobile-question")
        page.locator(".answer button[data-fragment]").first.click()
        page.locator("iframe").wait_for()
        snap("mobile-source")
        button("Закрыть").click()
        nav("Занятия")
        snap("mobile-lessons")
        check("Консоль и HTTP " + str(errors), not errors)
        (out / "report.json").write_text(
            json.dumps(
                {"health": version, "checks": checks, "full": full, "browser": browser.version},
                ensure_ascii=False,
                indent=2,
            )
        )
    except Exception:
        page.screenshot(path=out / "failure.png")
        print(page.url, errors)
        raise
    finally:
        ctx.close()
        browser.close()
    if record:
        import subprocess

        target = Path(os.getenv("RECORD_TO", "docs/defense/demo.mp4"))
        subprocess.run(
            [
                "ffmpeg",
                "-v",
                "error",
                "-y",
                "-i",
                str(page.video.path()),
                "-pix_fmt",
                "yuv420p",
                "-c:v",
                "libx264",
                "-crf",
                "23",
                "-movflags",
                "+faststart",
                str(target),
            ],
            check=True,
        )
