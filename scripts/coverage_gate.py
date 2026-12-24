"""Два независимых порога. Список модулей сверяется с рабочим деревом."""

import json
from pathlib import Path
from typing import Any

DOMAIN = {
    "domain",
    "ingestion",
    "imports",
    "schedule",
    "decisions",
    "worker",
    "retrieval",
    "materials",
    "ai",
    "openrouter",
    "analysis",
    "providers",
    "remote_media",
    "examples",
}


def totals(py: dict[str, Any], web: dict[str, Any]) -> dict[str, Any]:
    table = {}
    files = {Path(k).name: s["summary"] for k, s in py["files"].items()}
    for p in Path("src/lecturemind").rglob("*.py"):
        data = files[p.name]
        table[str(p)] = (data["covered_lines"], data["num_statements"], p.stem in DOMAIN)
    ui = {Path(k).resolve(): v["lines"] for k, v in web.items() if k != "total"}
    for p in Path("web/src").rglob("*.ts*"):
        data = ui[p.resolve()]
        table[str(p)] = (data["covered"], data["total"], True)
    if not ui or not DOMAIN.issubset({Path(f).stem for f in table}):
        raise ValueError("Нет модуля")
    result: dict[str, Any] = {"modules": table}
    for group, gate in [("all", 70), ("business", 80)]:
        measured = [line for line in table.values() if group == "all" or line[2]]
        covered = sum(s[0] for s in measured)
        total = sum(s[1] for s in measured)
        if not total:
            raise ValueError("Нет измерений")
        result[group] = {
            "covered": covered,
            "total": total,
            "percent": round(100 * covered / total, 3),
            "pass": 100 * covered >= gate * total,
        }
    return result


if __name__ == "__main__":
    report = totals(
        json.loads(Path("artifacts/python.json").read_text()),
        json.loads(Path("web/coverage/coverage-summary.json").read_text()),
    )
    Path("artifacts/gate.json").write_text(json.dumps(report, indent=2))
    print(report["all"], report["business"])
    if not (report["all"]["pass"] and report["business"]["pass"]):
        raise SystemExit(1)
