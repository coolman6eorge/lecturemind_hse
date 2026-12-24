"""US-002, US-003, US-010. Открытые синтетические материалы и граничные случаи."""

import json
import stat
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

import pytest
from pypdf import PdfWriter

from lecturemind.ingestion import archive, ignored, parse

ROOT = Path(__file__).parent / "fixtures"
ZONE = "Europe/Moscow"


def test_revisions() -> None:
    claims = []
    for p in sorted((ROOT / "samples").glob("0[123]*.zip")):
        assert archive(p) == "telegram"
        records = parse(p, "telegram", ZONE)
        assert [x["locator"]["message_id"] for x in records[:7]] == list(range(101, 108))
        assert records[0]["locator"]["chat_id"] == "7001"
        assert records[0]["locator"]["author_id"] == "user1"
        assert records[5]["locator"]["author_id"] == "user3"
        assert records[3]["locator"]["reply_to"] == 103
        claims.append(records)
    assert claims[0] == claims[1][:-1] == claims[2][:-1]
    assert claims[1][-1]["locator"]["edited"] is None
    assert claims[2][-1]["locator"]["edited"] == "2026-12-14T12:15:00+03:00"


def test_time_priority_and_entities(tmp_path: Path) -> None:
    path = tmp_path / "telegram.zip"
    payload = {
        "messages": [
            {"type": "service", "id": 9},
            {"text": ""},
            {
                "id": 10,
                "date": "2026-12-13",
                "date_unixtime": "0",
                "forwarded_from": "A",
                "text": ["начало", {"text": "\nконец"}, None],
            },
            {
                "id": 11,
                "date": "2026-11-09T23:11:20-01:00",
                "date_unixtime": "bad",
                "text": "явная зона",
            },
            {"id": 12, "date": "2026-11-09T23:11:20", "text": "без зоны"},
        ]
    }
    with ZipFile(path, "w") as z:
        z.writestr("result.json", json.dumps(payload))
    data = parse(path, "telegram", ZONE, "mapped")
    assert len(data) == 3
    assert data[0]["text"] == "начало\nконец"
    assert data[0]["locator"]["forwarded"]
    assert data[0]["locator"]["chat_id"] == "mapped"
    assert [r["locator"]["published"] for r in data] == [
        "1970-01-01T03:00:00+03:00",
        "2026-11-10T03:11:20+03:00",
        "2026-11-09T23:11:20+03:00",
    ]


def test_html_joined() -> None:
    path = ROOT / "samples/04_telegram_html.zip"
    rows = parse(path, "telegram", ZONE)
    assert [x["locator"]["message_id"] for x in rows] == [501, 502, 503, 504]
    assert rows[1]["locator"]["author"] == "Ведущий"
    assert not rows[1]["locator"]["author_id"]
    assert rows[1]["locator"]["published"] == "2026-11-08T10:11:00+03:00"


def test_html_page_and_service_boundary(tmp_path: Path) -> None:
    path = tmp_path / "chat.zip"

    def msg(i: int, day: int = 1, author: str = "", state: str = "joined") -> str:
        owner = f'<b class="from_name">{author}</b>' if author else ""
        return f'''<div class="message {state}" id="message{i}"><div class="body">
        {owner}<div class="date" title="{day}.12.2026 10:00 UTC+03:00"></div>
        <div class="reply_to"><a href="#go_to_message1">Ссылка</a></div>
        <div class="text">А<br/>Б<b>В</b><script>hidden</script></div></div></div>'''

    with ZipFile(path, "w") as z:
        z.writestr("messages10.html", msg(11))
        z.writestr("messages2.html", msg(10, author="В"))
        z.writestr(
            "messages.html",
            msg(1, author="А") + msg(2, 2) + msg(3, author="Б") + msg(4, state="service") + msg(5),
        )
    data = parse(path, "telegram", ZONE)
    assert [x["locator"]["author"] for x in data] == ["А", None, "Б", None, "В", None]
    assert data[-1]["text"] == "А\nБВ" and data[-1]["locator"]["reply_to"] == 1


def test_pdf_pages() -> None:
    rows = parse(ROOT / "samples/05_guidelines.pdf", "pdf", ZONE)
    assert [row["locator"]["page"] for row in rows] == [1, 2]
    assert "Зелёный маяк" in rows[1]["text"] and "демонстрацию" in rows[0]["text"]


def test_pdf_status(tmp_path: Path) -> None:
    path = tmp_path / "p.pdf"
    pdf = PdfWriter()
    pdf.add_blank_page(150, 150)
    pdf.write(path)
    with pytest.raises(ValueError, match="нет текста"):
        parse(path, "pdf", ZONE)
    pdf.encrypt("test")
    pdf.write(path)
    with pytest.raises(ValueError, match="защищён"):
        parse(path, "pdf", ZONE)
    path.write_bytes(b"bad")
    with pytest.raises(ValueError, match="Повреждён"):
        parse(path, "pdf", ZONE)


def test_partial_text(tmp_path: Path) -> None:
    text = "Строка. " * 700
    path = tmp_path / "p.txt"
    path.write_text(text)
    rows = parse(path, "txt", ZONE)
    assert "".join(r["text"] for r in rows) == text
    for row in rows:
        loc = row["locator"]
        assert "start_ms" not in loc
        assert text[loc["offset"] : loc["end_offset"]] == row["text"]


@pytest.mark.parametrize(
    ("kind", "timing"),
    [("srt", "00:01:02,123 --> 00:01:03,456"), ("vtt", "01:02.123 --> 01:03.456 position:10%")],
)
def test_timecoded_text(tmp_path: Path, kind: str, timing: str) -> None:
    path = tmp_path / "p"
    path.write_text(f"WEBVTT\n\n1\n{timing}\nРеплика")
    row = parse(path, kind, ZONE)[0]
    assert (
        row["text"] == "Реплика"
        and row["locator"]["start_ms"] == 62123
        and row["locator"]["end_ms"] == 63456
    )


@pytest.mark.parametrize(
    ("kind", "text"),
    [
        ("srt", "00:03,003 --> 00:02,000\nX"),
        ("vtt", "00:60.000 --> 10:00.000\nX"),
        ("srt", "1 --> 2"),
        ("txt", ""),
        ("txt", "a\0b"),
        ("other", "t"),
    ],
)
def test_text_error(tmp_path: Path, kind: str, text: str) -> None:
    path = tmp_path / "p"
    path.write_text(text)
    with pytest.raises(ValueError):
        parse(path, kind, ZONE)


def test_lecture_zip(tmp_path: Path) -> None:
    assert ignored("__MACOSX/._file")
    assert ignored("A/.DS_Store")
    path = ROOT / "batch/A_same_files.zip"
    assert archive(path) == "zip"
    with pytest.raises(ValueError, match="нет экспорта"):
        parse(path, "telegram", ZONE)


@pytest.mark.parametrize(
    "member", ["../x", "/tmp/x", "C:/x", "a\\b", "a/b/c/d/e/f/g/h/i", "nested.zip", "foo.TXT"]
)
def test_bad_zip(tmp_path: Path, member: str) -> None:
    path = tmp_path / "bad.zip"
    with ZipFile(path, "w") as z:
        z.writestr("foo.txt", "ok")
        z.writestr(member, "x")
    with pytest.raises(ValueError):
        archive(path)


def test_archive_rejections(tmp_path: Path) -> None:
    path = tmp_path / "bad.zip"
    path.write_bytes(b"foo")
    with pytest.raises(ValueError):
        archive(path)
    link = ZipInfo("link")
    link.external_attr = (stat.S_IFLNK | 0o777) << 16
    cases: list[tuple[str | ZipInfo, bytes]] = [
        (link, b"/etc"),
        ("nested", b"PK\x03\x04"),
        ("ratio", b"x" * 100000),
    ]
    for item, data in cases:
        with ZipFile(path, "w", compression=ZIP_DEFLATED) as z:
            z.writestr(item, data)
        with pytest.raises(ValueError):
            archive(path)
    with ZipFile(path, "w") as z:
        for i in range(1001):
            z.writestr(str(i), "")
    with pytest.raises(ValueError, match="1000"):
        archive(path)


def test_chat_validation(tmp_path: Path) -> None:
    path = tmp_path / "bad.zip"
    for payload in ["{", "[]", "{}"]:
        with ZipFile(path, "w") as z:
            z.writestr("result.json", payload)
        with pytest.raises(ValueError):
            parse(path, "telegram", ZONE)
    with ZipFile(path, "a") as z:
        z.writestr("folder/result.json", "{}")
    with pytest.raises(ValueError, match="несколько"):
        archive(path)


def test_desktop_export_reads_only_chat_pages(tmp_path: Path, monkeypatch) -> None:
    path = tmp_path / "Экспорт.zip"
    page = """
    <div class="message default" id="message14"><div class="body">
        <div class="date" title="3 декабря 2026, 12:34:56"></div>
        <div class="from_name">Преподаватель</div><div class="text">Объявление</div>
    </div></div>
    <div class="message default joined" id="message15"><div class="body">
        <div class="date" title="3&nbsp;декабря 2026 г., 12:35:01"></div>
        <div class="text">КТ-1 завтра</div>
    </div></div>
    <div class="message default joined" id="message16"><div class="body">
        <div class="date" title="4 ДЕКАБРЯ 2026, 8:00:00 UTC+05:00"></div>
        <div class="text">Утро</div>
    </div></div>"""
    with ZipFile(path, "w") as z:
        z.writestr("Export/files/проект.zip", b"PK\x03\x04")
        z.writestr("__MACOSX/Export/files/._проект.zip", b"AppleDouble")
        z.writestr("Export/files/result.json", b"not a chat")
        z.writestr("Export/files/messages.html", page)
        z.writestr("Export/files/данные.7z", b"attachment")
        z.writestr("Export/video_files/запись.mp4", b"unread")
        z.writestr("Export/messages.html", page)
    original = ZipFile.open

    def only_page(self, item, *args, **kwargs):
        assert item.filename == "Export/messages.html"
        return original(self, item, *args, **kwargs)

    monkeypatch.setattr(ZipFile, "open", only_page)
    assert archive(path) == "telegram"
    messages = parse(path, "telegram", ZONE)
    assert [r["text"] for r in messages] == ["Объявление", "КТ-1 завтра", "Утро"]
    assert [r["locator"]["published"] for r in messages] == [
        "2026-12-03T12:34:56+03:00",
        "2026-12-03T12:35:01+03:00",
        "2026-12-04T06:00:00+03:00",
    ]
    assert [r["locator"]["author"] for r in messages] == ["Преподаватель", "Преподаватель", None]


def test_json_export_skips_binary_attachments_and_keeps_limits(tmp_path: Path) -> None:
    path = tmp_path / "Telegram.zip"
    with ZipFile(path, "w") as z:
        z.writestr("result.json", json.dumps({"messages": [{"id": 8, "text": "Переписка"}]}))
        z.writestr("files/demo.zip", b"PK\x03\x04")
        z.writestr("files/demo.docx", b"PK\x03\x04")
    assert archive(path) == "telegram"
    assert [m["text"] for m in parse(path, "telegram", ZONE)] == ["Переписка"]
    with ZipFile(path, "a", compression=ZIP_DEFLATED) as z:
        z.writestr("files/compressed.zip", b"x" * 100000)
    with pytest.raises(ValueError, match="коэффициент"):
        archive(path)


@pytest.mark.parametrize("name", ["../files/data.zip", "files/../result.json", "/x.zip"])
def test_chat_does_not_bypass_path_validation(tmp_path: Path, name: str) -> None:
    path = tmp_path / "Telegram.zip"
    with ZipFile(path, "w") as z:
        z.writestr("messages.html", "<html></html>")
        z.writestr(name, "untrusted")
    with pytest.raises(ValueError, match="Опасный путь"):
        archive(path)


def test_chat_rejects_special_files_and_disguised_archives(tmp_path: Path) -> None:
    path = tmp_path / "Telegram.zip"
    link = ZipInfo("files/link.zip")
    link.external_attr = (stat.S_IFLNK | 0o777) << 16
    with ZipFile(path, "w") as z:
        z.writestr("messages.html", "<html></html>")
        z.writestr(link, "/tmp")
    with pytest.raises(ValueError, match="Ссылки"):
        archive(path)
    with ZipFile(path, "w") as z:
        z.writestr("messages.html", b"PK\x03\x04")
    with pytest.raises(ValueError, match="Вложенный ZIP"):
        archive(path)
