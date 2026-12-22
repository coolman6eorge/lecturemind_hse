"""NFR-006. Для этого опыта требуется только что проверенный снимок синтетического lm-cd-stage."""

import json
import re
import time
from contextlib import closing

import snapshot
import stage

stage.guard_local()
record = stage.load("current")
ident = stage.load("snapshot")["id"]
assert re.fullmatch(r"[a-f0-9]{32}", ident)
manifest = json.loads((snapshot.HOME / ident / "manifest.json").read_text())
assert record == manifest["image"]
assert record["release"] == record["scan"] == "PASS"
args = (record, stage.STAGE, snapshot.PORT)
assert snapshot.inspect_data(*args) == manifest["objects"]
for _ in range(2):
    stage.dc(*args, "exec", "-T", "api", "python", "-m", "lecturemind.seed")
stage.dc(*args, "down", "--timeout", "40")
start = time.monotonic()
stage.dc(*args, "up", "--no-build", "--wait", "--wait-timeout", "240")
elapsed = time.monotonic() - start
assert elapsed <= 600
for role in ["worker", "api"]:
    cid = stage.dc(*args, "ps", "-q", role)
    assert stage.run("docker", "inspect", "--format", "{{.Image}}", cid) == record["id"]
data = snapshot.inspect_data(*args)
assert data == manifest["objects"]
with closing(snapshot.login(snapshot.PORT, record)) as client:
    snapshot.verify(client, manifest["refs"])
stage.event(
    "restart",
    sha=record["sha"],
    project=stage.STAGE,
    port=snapshot.PORT,
    status="PASS",
    elapsed_s=round(elapsed, 3),
    commands=[
        "exec -T api python -m lecturemind.seed",
        "exec -T api python -m lecturemind.seed",
        "down --timeout 40",
        "up --no-build --wait --wait-timeout 240",
    ],
    counts=data["counts"],
    hashes=len(data["sha256"]),
    verified=[
        "migration",
        "sha256",
        "image_id",
        "relation_counts",
        "login",
        "KT-4",
        "message:101",
        "range:206",
        "decode:audio+video",
    ],
)
