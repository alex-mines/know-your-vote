"""The contest list (RESEARCH_SPEC.md section 7).

shared/contests/co-2026.json is owned by Alex and built from Colorado SOS data. This module only reads it.
Only the fields the research agent depends on are checked (id, type, title); everything else in a record
is passed to the agent as it is, so fields Alex adds do not need changes here.
"""

import json
import os
import re
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict

DEFAULT_PATH = Path(__file__).resolve().parents[3] / "shared" / "contests" / "co-2026.json"
CONTEST_ID = re.compile(r"co-2026-[a-z0-9]+(?:-[a-z0-9]+)*")

UNKNOWN_CONTEST = "UNKNOWN_CONTEST"
CONTESTS_UNAVAILABLE = "CONTESTS_UNAVAILABLE"


class ContestError(Exception):
    def __init__(self, code: str, detail: str = ""):
        super().__init__(f"{code}: {detail}" if detail else code)
        self.code = code


class Contest(BaseModel):
    model_config = ConfigDict(extra="allow")

    id: str
    type: Literal["candidate", "measure"]
    title: str
    official_urls: list[str] = []


def parse_contests(data) -> dict[str, dict]:
    """Contest records by ID. Accepts a list of records or {"contests": [...]}."""
    records = data.get("contests") if isinstance(data, dict) else data
    if not isinstance(records, list):
        raise ContestError(CONTESTS_UNAVAILABLE, "expected a list of contests")
    contests: dict[str, dict] = {}
    for record in records:
        contest = Contest.model_validate(record)
        if not CONTEST_ID.fullmatch(contest.id):
            raise ContestError(CONTESTS_UNAVAILABLE, f"bad contest id {contest.id!r}")
        if contest.id in contests:
            raise ContestError(CONTESTS_UNAVAILABLE, f"duplicate contest id {contest.id}")
        contests[contest.id] = contest.model_dump()
    return contests


@lru_cache(maxsize=1)
def load_contests() -> dict[str, dict]:
    path = Path(os.environ.get("KYV_CONTESTS_PATH") or DEFAULT_PATH)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ContestError(CONTESTS_UNAVAILABLE, f"{path}: {exc}") from None
    return parse_contests(data)


def get_contest(contest_id: str) -> dict:
    contest = load_contests().get(contest_id)
    if contest is None:
        raise ContestError(UNKNOWN_CONTEST, contest_id)
    return contest
