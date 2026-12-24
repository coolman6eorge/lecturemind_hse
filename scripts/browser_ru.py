"""Полный профиль на изолированном стенде после make demo SHOW_CALENDAR=1."""

import json
import os
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4
from zipfile import ZipFile

from demo_ru import local_url
from playwright.sync_api import expect, sync_playwright

base = str(local_url(os.environ["BASE_URL"])).rstrip("/")
out = Path(os.getenv("BROWSER_OUT", "artifacts/ru-browser"))
out.mkdir(exist_ok=True, parents=True)
record = "--record" in sys.argv
chrome = Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome")
checks = []
errors = []


def check(title, ok):
    if not ok:
        raise AssertionError(title)
    print("PASS", title, flush=True)
    checks.append(title)


def button(name):
    return page.get_by_role("button", name=name, exact=True).first


def nav(name):
    button(name).click()
    expect(page.locator("main h1").first).to_have_text(name)


def get(path):
    r = page.request.get(base + "/api/v1/" + path)
    assert r.ok, (path, r.status)
    return r.json()


def snap(name):
    page.wait_for_timeout(300)
    check(
        "Вёрстка · " + name, page.evaluate("document.documentElement.scrollWidth <= innerWidth+1")
    )
    page.screenshot(path=out / (name + ".png"))
    if record:
        page.wait_for_timeout(2000)


def ask(text):
    page.get_by_label("Ваш вопрос").fill(text)
    with page.expect_response(lambda r: r.url.endswith("/questions"), timeout=90000) as response:
        button("Отправить").click()
    expect(page.locator(".answer .bubble").first).to_have_text(text, timeout=10000)
    return response.value.json()


def upload(paths):
    nav("Занятия")
    page.locator("#files").set_input_files(paths)
    expect(page.get_by_label("Язык записи")).to_have_value("ru")
    if len(paths) > 1:
        snap("пять-файлов")
    with page.expect_response(lambda r: r.url.endswith("/complete")) as completed:
        button("Загрузить").click()
    batch = completed.value.json()
    assert len(batch["items"]) == len(paths)
    for _ in range(240):
        state = get("imports/" + str(batch["id"]))
        if all(i["job_state"] == "succeeded" for i in state["items"]):
            break
        assert not any(i["job_state"] == "failed" for i in state["items"]), state
        page.wait_for_timeout(500)
    else:
        raise TimeoutError("Не завершилась обработка")
    page.reload()
    return batch["course_id"]


def run(folder):
    page.goto(base)
    page.get_by_label("Логин").fill("student")
    page.get_by_label("Пароль").fill("student-demo")
    button("Войти").click()
    button("Примеры предметов").click()
    button("Добавить все предметы").wait_for()
    snap("каталог")
    with page.expect_download() as downloaded:
        page.get_by_role("link", name="Скачать ZIP «Алгоритмы»").click()
    with ZipFile(downloaded.value.path()) as archive:
        assert len(archive.namelist()) == 5 and all(
            Path(name).name == name for name in archive.namelist()
        )
        paths = [archive.extract(name, folder) for name in archive.namelist()]
    page.locator(".examples summary").click()
    with page.expect_download() as update:
        page.get_by_role("link", name="Перенос КТ-1 · Алгоритмы").click()
    move = folder / "Перенос.zip"
    update.value.save_as(move)
    button("Добавить все предметы").click()
    button("Календарь").click()
    with page.expect_response(lambda r: r.url.endswith("/api/v1/calendar")):
        button("Все предметы").click()
    page.get_by_label("Месяц", exact=True).select_option("2026-12")
    page.locator('[data-date="2026-12-24"]').wait_for()
    expect(page.locator(".cal-grid th")).to_have_count(7)
    cal = page.locator(".deadline-calendar")
    cal.scroll_into_view_if_needed()
    snap("календарь")
    page.set_viewport_size({"width": 390, "height": 844})
    cal.scroll_into_view_if_needed()
    snap("телефон")
    page.set_viewport_size({"width": 1440, "height": 960})
    page.locator('[data-date="2026-12-24"]').click()
    dialog = page.locator("dialog")
    expect(dialog).to_contain_text("Алгоритмы")
    expect(dialog).to_contain_text("Дизайн интерфейсов")
    snap("два-предмета")
    dialog.locator(".cal-choice").filter(has_text="Дизайн интерфейсов").first.click()
    expect(page.locator('[data-task="КТ-1"]')).to_contain_text("16:00")
    check(
        "Общий календарь открывает правильный предмет",
        "Дизайн интерфейсов" in page.locator(".courseSelector option:checked").inner_text(),
    )
    nav("Обзор")
    button("Весь семестр").click()
    expect(page.locator(".cal-grid")).to_have_count(2)
    page.locator(".deadline-calendar").scroll_into_view_if_needed()
    snap("семестр")
    examples = get("examples")
    assert len(examples) == 3
    for example in examples:
        button("Примеры предметов").click()
        button(f"Открыть пример «{example['name']}»").click()
        expect(page.locator("dialog")).to_have_count(0)
        expect(page.locator('[data-task="КТ-1"]')).to_be_visible()
        cid = int(page.get_by_label("Текущий курс").input_value())
        link = f"courses/{cid}"
        for _ in range(240):
            sources = get(link + "/sources")
            if all(s["status"] == "ready" for s in sources):
                break
            page.wait_for_timeout(500)
        assert len(sources) == 5 and len(get(link + "/lessons")) == 2
        for source in sources:
            assert source["status"] == "ready", source
            if source["kind"] == "mp4":
                fragments = get(f"sources/{source['id']}/fragments")
                assert fragments and any("а" in f["text"].lower() for f in fragments)
        deadlines = get(link + "/calendar")
        nav("Вопросы")
        for i in (1, 2):
            a = ask(f"Что требуется для КТ-{i}?")
            assert (
                a["status"] == "answered" and a["claims"][0]["citations"][0]["locator"]["page"] == i
            )
        answer = ask("Куда отправлять КТ-1?")
        assert answer["claims"][0]["citations"][0]["locator"]["message_id"] == 4
        answer = ask("Когда сдавать КТ-1?")
        assert "Подтверждённый срок" in answer["answer"]
        check(example["name"] + " · 5 файлов, 2 занятия, 4 срока и 4 ответа", len(deadlines) == 4)
    me = get("me")
    mode = {"openrouter": "OpenRouter", "local": "Локальные модели"}[me["llm_provider"]]
    expect(page.locator(".heading small")).to_have_text(mode)
    expect(page.get_by_label("Режим поиска")).to_have_value("hybrid")
    check(
        "Настройки модели заданы на сервере",
        page.get_by_label("Провайдер LLM").count() == 0
        and page.get_by_label("Ключ OpenRouter").count() == 0
        and page.get_by_label("Бесплатная модель").count() == 0
        and button("Проверить подключение").count() == 0
        and page.locator('input[type="password"]').count() == 0,
    )
    snap("режим")
    button("Новый курс").click()
    page.get_by_label("Название курса").fill("Алгоритмы · практикум")
    page.get_by_label("Семестр", exact=True).fill("Зима 2026/27 · " + uuid4().hex[:5])
    page.locator("dialog").get_by_role("button", name="Создать курс").click()
    expect(page.get_by_role("heading", name="Алгоритмы · практикум")).to_be_visible()
    cid = upload(paths)
    url = f"courses/{cid}/calendar"
    check("После ручной загрузки сроки ожидают решения", get(url) == [])
    nav("Материалы")
    page.locator(".filename").filter(has_text="01 Объявления").first.click()
    button("Доверять · user81").click()
    page.get_by_text("Доверенный автор", exact=True).first.wait_for()
    button("Закрыть").click()
    nav("Задания")
    task = page.locator('[data-task="КТ-1"]')
    task.locator(".fact").filter(has_text="Срок").get_by_role(
        "button", name="Подтвердить"
    ).first.click()
    expect(task.get_by_text("Подтверждено", exact=True).first).to_be_visible()
    assert get(url)[0]["deadline"] == "2026-12-24T18:00"
    nav("Вопросы")
    ans = ask("В каком массиве работает двоичный поиск?")
    check(
        "Серверная модель выбрала фрагмент русской записи",
        ans.get("generated")
        and ans.get("provider") == me["llm_provider"]
        and "отсортированном" in ans["answer"].lower()
        and ans["claims"][0]["citations"][0]["locator"]["type"] == "video",
    )
    page.locator(".answer button[data-fragment]").first.click()
    page.locator("video").wait_for()
    snap("видео")
    button("Закрыть").click()
    assert upload([str(move)]) == cid
    nav("Задания")
    task.scroll_into_view_if_needed()
    snap("перенос")
    assert get(url)[0]["deadline"] == "2026-12-24T18:00"
    button("Принять изменение").click()
    expect(button("Принять изменение")).to_have_count(0)
    check("Перенос 24 → 26 декабря после решения", get(url)[0]["deadline"] == "2026-12-26T18:00")
    button("Календарь").click()
    expect(page.locator('[data-date="2026-12-26"]')).to_be_visible()
    expect(page.locator('[data-date="2026-12-24"]')).to_have_count(0)
    check("Ошибок браузера и HTTP нет", not errors)


with sync_playwright() as pw, TemporaryDirectory() as tmp:
    browser = pw.chromium.launch(executable_path=chrome if chrome.exists() else None)
    screen = {"width": 1440, "height": 960}
    context = browser.new_context(
        viewport=screen,
        locale="ru-RU",
        record_video_dir=tmp if record else None,
        record_video_size=screen if record else None,
    )
    page = context.new_page()
    page.set_default_timeout(12000)
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.on("console", lambda e: errors.append(e.text[:140]) if e.type == "error" else None)
    page.on(
        "response",
        lambda r: errors.append(str(r.status) + " " + r.url) if r.status >= 400 else None,
    )
    try:
        version = page.request.get(base + "/health/ready").json()
        assert version["demo"]
        run(Path(tmp))
        (out / "report.json").write_text(
            json.dumps(
                {"health": version, "browser": browser.version, "checks": checks},
                ensure_ascii=False,
                indent=2,
            )
        )
    except Exception:
        page.screenshot(path=out / "failure.png")
        print(errors, page.url)
        raise
    finally:
        context.close()
        browser.close()
    if record:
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
                str(out / "пример.mp4"),
            ],
            check=True,
        )
