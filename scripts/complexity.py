"""Новые функции со сложностью выше порога требуют проверки и обоснования."""

import json
from pathlib import Path

from radon.complexity import cc_visit

results = {
    f"{p.stem}.{f.name}": f.complexity
    for p in Path("src").rglob("*.py")
    for f in cc_visit(p.read_text())
}
Path("artifacts").mkdir(exist_ok=True)
Path("artifacts/radon.json").write_text(json.dumps(results, indent=2))
review = Path("docs/quality/test-strategy.md").read_text().partition("## Разбор сложности\n")[2]
for name, n in results.items():
    if n > 15:
        if f"`{name}`" not in review:
            raise SystemExit(f"Нужно ревью {name} ({n})")
        print(name, n)
