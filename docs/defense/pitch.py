"""Локальная сборка презентации. Команда из корня проекта — make defense."""

from io import BytesIO
from pathlib import Path

from playwright.sync_api import sync_playwright
from pypdf import PdfReader

SOURCE = Path(__file__).with_suffix(".html").resolve()
CHROME = Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome")


def export() -> bytes:
    if not (
        SOURCE.parents[2] / "web/node_modules/@fontsource-variable/manrope/index.css"
    ).is_file():
        raise FileNotFoundError("Для шрифта Manrope выполните npm ci --prefix web.")
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=CHROME if CHROME.is_file() else None)
        page = browser.new_page(viewport={"width": 1280, "height": 720}, offline=True)
        page.emulate_media(media="print")
        page.goto(SOURCE.as_uri())
        page.evaluate("document.fonts.ready")
        errors = page.evaluate("""
        () => {
          const errors = [];
          const slides = [...document.querySelectorAll('section')];
          if (slides.length !== 10) errors.push('Ожидалось 10 слайдов');
          if (![...document.fonts].some(f => f.status === 'loaded' &&
              f.family.includes('Manrope'))) errors.push('Не загружен Manrope');
          for (const img of document.images) {
            if (!img.complete || !img.naturalWidth) errors.push(img.src);
          }
          slides.forEach((s, i) => {
            const heading = s.querySelector('h1,h2');
            if (heading.offsetHeight > parseFloat(getComputedStyle(heading).lineHeight) + 1)
              errors.push((i+1) + '. Перенос заголовка');
            const bottom = s.querySelector('footer').getBoundingClientRect().top;
            const bounds = s.getBoundingClientRect();
            for (const el of s.children) {
              const r = el.getBoundingClientRect();
              if (el.tagName !== 'FOOTER' && r.bottom > bottom - 10)
                errors.push((i+1) + '. До подписи осталось ' + (bottom-r.bottom).toFixed(0) + ' пкс');
              if (r.left < bounds.left || r.right > bounds.right || el.scrollWidth > el.clientWidth + 1 &&
                  getComputedStyle(el).overflow === 'visible')
                errors.push((i+1) + '. Проверьте ширину ' + el.className);
            }
          });
          return errors;
        }
        """)
        if errors:
            raise ValueError("\n".join(errors))
        data = page.pdf(print_background=True, prefer_css_page_size=True)
        browser.close()
        return data


def main() -> None:
    data = export()
    pdf = PdfReader(BytesIO(data))
    if len(pdf.pages) != 10:
        raise ValueError(f"В PDF страниц {len(pdf.pages)}, ожидалось 10.")
    for i, page in enumerate(pdf.pages, start=1):
        content = page.extract_text()
        if sum("а" <= c <= "я" for c in content.lower()) < 50:
            raise ValueError(f"Страница {i}. Не удалось прочитать кириллицу.")
    target = SOURCE.with_suffix(".pdf")
    target.write_bytes(data)
    print(f"Готово. Проверены 10 слайдов, кириллица и иллюстрации. Файл {target}")


if __name__ == "__main__":
    main()
