import json
import subprocess
import sys
from pathlib import Path

root = Path("artifacts")
root.mkdir(exist_ok=True)
tasks = [
    ("bandit", [sys.executable, "-m", "bandit", "-r", "src", "-f", "json", "-ll"]),
    (
        "pip",
        [
            sys.executable,
            "-m",
            "pip_audit",
            "--disable-pip",
            "--no-deps",
            "-r",
            "requirements.txt",
            "-f",
            "json",
        ],
    ),
    (
        "pip-ai",
        [
            sys.executable,
            "-m",
            "pip_audit",
            "--disable-pip",
            "--no-deps",
            "-r",
            "requirements-ai.txt",
            "-f",
            "json",
        ],
    ),
    ("npm", ["npm", "audit", "--audit-level=high", "--json"]),
]
status = {}
for name, cmd in tasks:
    with (root / f"{name}.json").open("w") as stream:
        r = subprocess.run(cmd, cwd="web" if name == "npm" else ".", stdout=stream, timeout=240)
    status[name] = r.returncode
print(json.dumps(status))
raise SystemExit(int(any(status.values())))
