import json
import os
from functools import lru_cache
from pathlib import Path

DEFAULT_PATH = Path(__file__).resolve().parents[2] / "frontend" / "src" / "content" / "survey-content.json"


@lru_cache(maxsize=1)
def load_content() -> dict:
    path = Path(os.environ.get("KYV_CONTENT_PATH", DEFAULT_PATH))
    return json.loads(path.read_text(encoding="utf-8"))


def get_statement(statement_id: str) -> dict | None:
    for statement in load_content()["statements"]:
        if statement["id"] == statement_id:
            return statement
    return None
