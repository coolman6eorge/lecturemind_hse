"""Проверка всех ссылок и уникальности составных критериев."""

import re
from pathlib import Path

docs = Path("docs")
req = docs / "requirements"
story = (req / "stories.md").read_text()
trace = (req / "traceability.md").read_text()
usm = (req / "usm.svg").read_text()
ids = []
checks = []
for card in story.split("\n## ")[1:]:
    key = card[:6]
    assert key in usm and "Must" in card and "BR-" in card
    ids.append(key)
    ac = re.findall(r"\*\*(AC-\d+)\*\*", card)
    assert len(ac) >= 2 and len(ac) == len(set(ac))
    for code in ac:
        full = key + "/" + code
        checks.append(full)
        lines = [s for s in trace.splitlines() if full in s]
        assert len(lines) == 1 and "AT-" in lines[0] and "D-" in lines[0], full
assert len(ids) == len(set(ids)) == 11
for file, prefix, total in [
    (req / "nfr.md", "NFR", 14),
    (docs / "product/brief.md", "BR", 3),
]:
    rows = re.findall(r"^\|(" + prefix + r"-\d+)(?: |\|)", file.read_text(), re.M)
    assert len(rows) == len(set(rows)) == total and all(r in trace for r in rows)


def anchors(file: Path) -> set[str]:
    text = file.read_text()
    headings = re.findall(r"^#{1,6} (.+)$", text, re.M)
    return set(re.findall(r'<a id="([^"]+)"', text)) | {
        re.sub(r"[^\w -]", "", title.lower()).replace(" ", "-") for title in headings
    }


for f in [
    Path("README.md"),
    Path("CHANGELOG.md"),
    Path("evaluations/README.md"),
    *docs.rglob("*.md"),
]:
    for link in re.findall(r"\]\(([^)]+)\)", f.read_text()):
        if "://" in link:
            continue
        path, _, fragment = link.partition("#")
        target = f.parent / path if path else f
        assert target.exists(), (f, link)
        if fragment and target.suffix == ".md":
            assert fragment in anchors(target), (f, link)
print(f"Проверено {len(ids)} историй, {len(checks)} критериев, 3 цели, 14 НФТ и ссылки.")
