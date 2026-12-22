"""Собирает проверенные для распространения результаты без конфигурации, томов и БД."""

import hashlib
import json
import os
import subprocess
from pathlib import Path
from shutil import copyfile


def git(*args):
    return subprocess.check_output(["git", *args], text=True).strip()


def main():
    head = git("rev-parse", "HEAD")
    sha = git("rev-parse", os.getenv("TESTED_SHA", "HEAD") + "^{commit}")
    target = Path("artifacts/evidence") / head
    target.mkdir(parents=True, exist_ok=True)
    files = {}
    for path in [
        Path("docs/quality/raw"),
        Path("evaluations/results"),
        Path("docs/defense"),
        Path("docs/acceptance"),
        Path("artifacts"),
    ]:
        for f in (
            sorted(path.rglob("*"))
            if path.name != "artifacts"
            else [
                path / s
                for s in [
                    "gate.json",
                    "acceptance.json",
                    "browser/report.json",
                    "browser-basic/report.json",
                    "evaluation.json",
                ]
            ]
        ):
            if (
                not f.is_file()
                or f.is_symlink()
                or f.suffix
                not in {
                    ".json",
                    ".jsonl",
                    ".csv",
                    ".txt",
                    ".xml",
                    ".md",
                    ".mp4",
                    ".png",
                    ".pdf",
                    ".gz",
                    ".prom",
                    ".sha256",
                    ".html",
                    ".svg",
                    ".py",
                }
            ):
                continue
            dst = target / f
            dst.parent.mkdir(exist_ok=True, parents=True)
            copyfile(f, dst)
            files[str(f)] = hashlib.sha256(dst.read_bytes()).hexdigest()
    if not files:
        raise SystemExit("Нет опубликованных проверок")
    manifest = {
        "tested_sha": sha,
        "checkout": head,
        "tags": git("tag", "--points-at", sha).splitlines(),
        "commands": ["make acceptance", "make record-demo", "make defense", "make evidence"],
        "sha256": files,
    }
    release = Path("docs/quality/release.json")
    if release.exists():
        manifest["release"] = json.loads(release.read_text())
        if not os.getenv("TESTED_SHA"):
            manifest["tested_sha"] = manifest["release"]["tested_sha"]
            manifest["tags"] = git("tag", "--points-at", manifest["tested_sha"]).splitlines()
    (target / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n")
    print(target, len(files))


if __name__ == "__main__":
    main()
