import copy
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.research.contests import UNKNOWN_CONTEST
from app.research.service import NOT_BUILT, ServiceError

FIXTURES = Path(__file__).parent / "fixtures"
AMENDMENT = "co-2026-amendment-87"
SENATE = "co-2026-us-senate"
RIVERA = "co-2026-us-senate--alex-rivera"
LEE = "co-2026-us-senate--jordan-lee"
ORTIZ = "co-2026-us-senate--sam-ortiz"


def pytest_configure(config):
    config.addinivalue_line("markers", "live: calls the real Anthropic API; run with pytest -m live")


def pytest_collection_modifyitems(config, items):
    if "live" in (config.getoption("-m") or ""):
        return
    skip = pytest.mark.skip(reason="live test: run with pytest -m live")
    for item in items:
        if "live" in item.keywords:
            item.add_marker(skip)


def load(name: str) -> dict:
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


@pytest.fixture
def profile_data() -> dict:
    return load("profile_fiscal_con_social_lib.json")


@pytest.fixture
def amendment() -> dict:
    return load("research_amendment_87.json")


@pytest.fixture
def senate() -> dict:
    return load("research_us_senate.json")


@pytest.fixture(autouse=True)
def default_cutoff(monkeypatch):
    """Tests run with the default cutoff (election day) unless they set KYV_SOURCES_BEFORE themselves."""
    monkeypatch.delenv("KYV_SOURCES_BEFORE", raising=False)


class FakeResearch:
    """Stands in for ResearchService.get. Records every call so tests can check that no build was allowed."""

    def __init__(self, results: dict[str, dict], known: tuple[str, ...] = (AMENDMENT, SENATE)):
        self.results = results
        self.known = set(known) | set(results)
        self.calls: list[dict] = []

    async def get(self, contest_id, *, cached_only=False, allow_build):
        self.calls.append({"contest_id": contest_id, "cached_only": cached_only, "allow_build": allow_build()})
        if contest_id not in self.known:
            raise ServiceError(UNKNOWN_CONTEST)
        if contest_id not in self.results:
            raise ServiceError(NOT_BUILT)
        return copy.deepcopy(self.results[contest_id])


class FakeModel:
    """Returns the queued answers in order, as structured-output text blocks."""

    def __init__(self, *answers):
        self.answers = list(answers)
        self.calls: list[dict] = []

    async def create(self, **params):
        self.calls.append(params)
        answer = self.answers.pop(0)
        text = answer if isinstance(answer, str) else json.dumps(answer)
        return SimpleNamespace(stop_reason="end_turn", content=[SimpleNamespace(type="text", text=text)])

    def prompt_text(self, call: int = 0) -> str:
        return self.calls[call]["messages"][0]["content"]


def issue(topic_id, relations, claim_ids, detail="What the contest does on this topic.", explanation=None):
    """One submitted issue. relations: (statement_id, stance, relation) for every answered statement of the topic."""
    return {
        "topic_id": topic_id,
        "statements": [{"statement_id": s, "stance": v, "relation": r} for s, v, r in relations],
        "contest_detail": detail,
        "explanation": explanation or "Your answer is compared with what the research says on this topic.",
        "claim_ids": claim_ids,
    }


def amendment_answer() -> dict:
    """Taxes differs, education and healthcare match (proposal example 5)."""
    return {"subjects": [{
        "subject_key": AMENDMENT,
        "issues": [
            issue("taxes_spending", [("s01", 2, "opposite"), ("s02", 2, "opposite"), ("s03", -2, "opposite")],
                  ["m1", "m2", "m4", "m5"], "Replaces the flat income tax with graduated rates",
                  "You strongly disagreed with higher tax rates for higher incomes. The measure would introduce graduated rates, so it differs from your answer."),
            issue("education", [("s08", 2, "same"), ("s09", -1, "not_addressed")], ["m6", "m8"],
                  "Sends half of the new revenue to K-12 schools"),
            issue("healthcare", [("s06", 1, "same"), ("s07", -1, "not_addressed")], ["m7"],
                  "Sends half of the new revenue to lowering health insurance costs"),
        ],
        "alignment_points": ["The new revenue would go to schools and health care, where you want more public help."],
        "difference_points": ["The graduated rates differ from your preference for lower taxes and a firm spending limit."],
        "narrative": "Three topics could be compared for Amendment 87. On taxes and state spending, your most important "
                     "topic, your answers differ from what the measure would do. On public schools and health care, your "
                     "answers match where the new revenue would go. The final decision is yours.",
    }]}


def senate_answer() -> dict:
    return {"subjects": [
        {
            "subject_key": RIVERA,
            "issues": [
                issue("taxes_spending", [("s01", 2, "opposite"), ("s02", 2, "not_addressed"), ("s03", -2, "opposite")], ["r1"], "Raise taxes on income above $400,000"),
                issue("abortion", [("s10", 2, "same"), ("s11", -2, "same")], ["r2"], "Federal law protecting abortion access"),
            ],
            "alignment_points": ["Your answers on abortion match Alex Rivera's position."],
            "difference_points": ["Your answers on taxes differ from Alex Rivera's position."],
            "narrative": "Two topics could be compared for Alex Rivera. Your answers differ on taxes and match on abortion. The final decision is yours.",
        },
        {
            "subject_key": LEE,
            "issues": [
                issue("taxes_spending", [("s01", 2, "same"), ("s02", 2, "not_addressed"), ("s03", -2, "not_addressed")], ["l1"], "Make the 2017 federal tax cuts permanent"),
                issue("immigration", [("s12", 0, "same"), ("s13", 0, "opposite")], ["l2"], "More funding for border enforcement"),
            ],
            "alignment_points": ["Your answers on taxes match Jordan Lee's position."],
            "difference_points": [],
            "narrative": "Two topics could be compared for Jordan Lee. Your answers match on taxes, and immigration is unclear. The final decision is yours.",
        },
    ]}
