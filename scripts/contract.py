import json
import sys
from pathlib import Path

from lecturemind.api import app

schema = app.openapi()
path = Path("api/openapi.json")
if "--check" in sys.argv:
    if json.loads(path.read_text()) != schema:
        raise SystemExit("OpenAPI устарела")
else:
    path.write_text(json.dumps(schema, ensure_ascii=False, indent=2) + "\n")
