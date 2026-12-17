"""Guards the public HTTP contract during the modular refactor.

Moving routers, schemas or models must not change routes, operation ids or schema
names. FastAPI derives some component names from module paths, so an accidental
rename shows up here.

Regenerate after an intended API change:
    UPDATE_OPENAPI_SNAPSHOT=1 pytest backend/tests/contracts/test_openapi_snapshot.py
"""

import json
import os
from pathlib import Path

from backend.app.main import app

SNAPSHOT = Path(__file__).parent / "snapshots" / "openapi.json"


def _render(spec: dict) -> str:
    return json.dumps(spec, indent=2, sort_keys=True, ensure_ascii=False) + "\n"


def test_openapi_matches_snapshot() -> None:
    current = _render(app.openapi())
    if os.environ.get("UPDATE_OPENAPI_SNAPSHOT") == "1":
        SNAPSHOT.parent.mkdir(parents=True, exist_ok=True)
        SNAPSHOT.write_text(current, encoding="utf-8", newline="\n")
    expected = SNAPSHOT.read_text(encoding="utf-8")
    assert current == expected, (
        "OpenAPI spec changed. If intended, regenerate with UPDATE_OPENAPI_SNAPSHOT=1."
    )
