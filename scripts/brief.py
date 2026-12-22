"""Проверка печатного объёма паспорта в Chromium."""

from pathlib import Path
import markdown
from playwright.sync_api import sync_playwright
from pypdf import PdfReader

target = Path("tmp/pdfs/brief.pdf")
target.parent.mkdir(parents=True, exist_ok=True)
with sync_playwright() as pw:
    chrome = Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome")
    browser = pw.chromium.launch(executable_path=chrome if chrome.exists() else None)
    page = browser.new_page()
    page.set_content(
        """<style>@page{size:A4;margin:16mm}body{font:11pt/1.35 Arial;color:#19354a}h1{font-size:20pt} h2{color:#10665d;font-size:15pt}table{border-collapse:collapse;font-size:10pt} th,td{border:1px solid #ccc;padding:6px;vertical-align:top}tr{break-inside:avoid}</style>"""
        + markdown.markdown(
            Path("docs/product/brief.md").read_text(), extensions=["tables"]
        )
    )
    page.pdf(path=target, prefer_css_page_size=True)
    browser.close()
pages = PdfReader(target).pages
print("Страниц", len(pages), "знаков", [len(p.extract_text()) for p in pages])
assert 3 <= len(pages) <= 5
