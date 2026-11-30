"""The contest list (RESEARCH_SPEC.md section 7).

shared/contests/co-2026.json is owned by Alex and built from Colorado SOS data. This module only reads it.
Only the fields the research agent depends on are checked (id, type, title, candidates); everything else
in a record is passed to the agent as it is, so fields Alex adds do not need changes here.

Candidate IDs: each candidate in a candidate contest has a stable `id`, `<contest id>--<name slug>`, for
example `co-2026-us-senate--jane-doe`. The file may give it; otherwise it is derived from the name here.
Results carry it as `candidate_id`, so the comparison agent never matches candidates by name.
"""

import json
import os
import re
import unicodedata
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, ValidationError

DEFAULT_PATH = Path(__file__).resolve().parents[3] / "shared" / "contests" / "co-2026.json"
CONTEST_ID = re.compile(r"co-2026-[a-z0-9]+(?:-[a-z0-9]+)*")
CANDIDATE_ID = re.compile(r"(co-2026-[a-z0-9]+(?:-[a-z0-9]+)*)--[a-z0-9]+(?:-[a-z0-9]+)*")

UNKNOWN_CONTEST = "UNKNOWN_CONTEST"
CONTESTS_UNAVAILABLE = "CONTESTS_UNAVAILABLE"


class ContestError(Exception):
    def __init__(self, code: str, detail: str = ""):
        super().__init__(f"{code}: {detail}" if detail else code)
        self.code = code


class ContestCandidate(BaseModel):
    model_config = ConfigDict(extra="allow")

    id: str | None = None
    name: str
    party: str | None = None


class Contest(BaseModel):
    model_config = ConfigDict(extra="allow")

    id: str
    type: Literal["candidate", "measure"]
    title: str
    official_urls: list[str] = []
    candidates: list[ContestCandidate] = []


def slugify(name: str) -> str:
    """"José O'Neil Jr." -> "jose-o-neil-jr"."""
    ascii_name = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "-", ascii_name.lower()).strip("-")


def candidate_id(contest_id: str, name: str) -> str:
    return f"{contest_id}--{slugify(name)}"


def parse_contests(data) -> dict[str, dict]:
    """Contest records by ID. Accepts a list of records or {"contests": [...]}."""
    records = data.get("contests") if isinstance(data, dict) else data
    if not isinstance(records, list):
        raise ContestError(CONTESTS_UNAVAILABLE, "expected a list of contests")
    contests: dict[str, dict] = {}
    for index, record in enumerate(records):
        try:
            contest = Contest.model_validate(record)
        except ValidationError as exc:
            # A record missing id or title, or with an unknown type: the file is broken, like a bad ID.
            where = record.get("id") if isinstance(record, dict) and isinstance(record.get("id"), str) else f"record {index}"
            problems = "; ".join(f"{'.'.join(map(str, e['loc'])) or 'record'}: {e['msg']}" for e in exc.errors())
            raise ContestError(CONTESTS_UNAVAILABLE, f"{where}: {problems}") from None
        if not CONTEST_ID.fullmatch(contest.id):
            raise ContestError(CONTESTS_UNAVAILABLE, f"bad contest id {contest.id!r}")
        if contest.id in contests:
            raise ContestError(CONTESTS_UNAVAILABLE, f"duplicate contest id {contest.id}")
        _check_candidates(contest)
        contests[contest.id] = contest.model_dump()
    return contests


def _check_candidates(contest: Contest) -> None:
    """Fill missing candidate IDs and check that every ID belongs to this contest and is unique in it."""
    if contest.type == "measure" and contest.candidates:
        raise ContestError(CONTESTS_UNAVAILABLE, f"{contest.id}: a measure has no candidates")
    seen: set[str] = set()
    for person in contest.candidates:
        person.id = person.id or candidate_id(contest.id, person.name)
        match = CANDIDATE_ID.fullmatch(person.id)
        if not match or match.group(1) != contest.id:
            raise ContestError(CONTESTS_UNAVAILABLE, f"bad candidate id {person.id!r} in {contest.id}")
        if person.id in seen:
            raise ContestError(CONTESTS_UNAVAILABLE, f"duplicate candidate id {person.id}")
        seen.add(person.id)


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
