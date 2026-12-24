"""Writes `backend/openapi.json`, the contract the frontend client is checked against (#1948).

    uv run python scripts/export_openapi.py
"""
import json
import os
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
TARGET = BACKEND / "openapi.json"


def render() -> str:
    from app.main import app

    return json.dumps(app.openapi(), indent=2, ensure_ascii=False, sort_keys=True) + "\n"


if __name__ == "__main__":
    sys.path.insert(0, str(BACKEND))
    # The schema depends on the code alone: never read `.env`, never open its database.
    os.environ["DATABASE_URL"] = "sqlite://"
    from app.core.config import Settings

    Settings.model_config["env_file"] = None
    TARGET.write_text(render(), encoding="utf-8")
    print(TARGET)
