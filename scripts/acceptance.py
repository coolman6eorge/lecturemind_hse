"""Последовательный прогон локального стенда. Протокол сохраняется и при падении."""

import json
import os
import subprocess
import time
from datetime import datetime, timezone
from pathlib import Path


def main():
    out = Path("artifacts/acceptance.json")
    out.parent.mkdir(exist_ok=True)
    sha = subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip()
    if subprocess.check_output(["git", "status", "--porcelain"]):
        raise SystemExit("Для поставки требуется чистая рабочая копия")
    stages = [
        ("cd-test", "001–007,009–011,014,016,019,020"),
        ("e2e", "002,003,005,007,010"),
        ("rollback-test", "014"),
        ("backup-test", "015"),
        ("restore-test", "015"),
        ("cd-ai-test", "008,010,014"),
        ("full", "005,007,008,010,018,020,022"),
        ("eval-ai", "017,018,022"),
        ("recovery-test", "012,021"),
        ("load-test", "013"),
    ]
    report = {"sha": sha, "date": datetime.now(timezone.utc).isoformat(), "steps": []}
    failed = set()
    for name, ats in stages:
        cmd = ["make", name]
        env = os.environ.copy()
        env["BASE_URL"] = "http://127.0.0.1:58084"
        env["BROWSER_OUT"] = "artifacts/browser-basic"
        if name == "full":
            cmd = [".venv/bin/python", "scripts/browser.py", "--full"]
            env.update(BASE_URL="http://127.0.0.1:58087", BROWSER_OUT="artifacts/browser")
        start = time.monotonic()
        parent = {
            "full": "cd-ai-test",
            "restore-test": "backup-test",
            "backup-test": "rollback-test",
            "e2e": "cd-test",
            "rollback-test": "cd-test",
            "cd-ai-test": "cd-test",
        }.get(name)
        if parent in failed:
            status = "BLOCKED"
        else:
            status = "PASS" if subprocess.run(cmd, env=env).returncode == 0 else "FAIL"
        if status != "PASS":
            failed.add(name)
        report["steps"].append(
            {
                "command": " ".join(cmd),
                "at": ats,
                "status": status,
                "seconds": round(time.monotonic() - start, 3),
            }
        )
        out.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n")
    raise SystemExit(int(bool(failed)))


if __name__ == "__main__":
    main()
