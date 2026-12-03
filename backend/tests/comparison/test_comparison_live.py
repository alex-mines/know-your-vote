"""Live comparisons against the real Claude API. Run with: cd backend && uv run --env-file .env pytest -m live"""

import asyncio
import json
import os

import pytest

from app.comparison.agent import EM_DASH, AnthropicComparisonModel, ComparisonAgent
from app.models import Profile
from tests.comparison.conftest import AMENDMENT, FIXTURES, FakeResearch


@pytest.mark.live
async def test_live_amendment_87(profile_data, amendment):
    if not os.environ.get("ANTHROPIC_API_KEY"):
        pytest.skip("ANTHROPIC_API_KEY is not set")
    agent = ComparisonAgent(research=FakeResearch({AMENDMENT: amendment}))
    result = await agent.compare(Profile.model_validate(profile_data), AMENDMENT)

    (subject,) = result.subjects
    alignments = {issue.topic_id: issue.alignment for issue in subject.issues}
    assert set(alignments) == {"taxes_spending", "healthcare", "education"}
    assert alignments["taxes_spending"] == "differs"
    assert "matches" in (alignments["education"], alignments["healthcare"])
    assert subject.narrative.endswith("The final decision is yours.")
    assert EM_DASH not in subject.narrative
    assert "you should vote" not in subject.narrative.lower()


def real_research(contest_id: str) -> dict:
    return json.loads((FIXTURES / f"{contest_id}.json").read_text(encoding="utf-8"))


def check_live_subject(subject):
    t = subject.tally
    assert t.compared == t.matches + t.differs + t.mixed
    assert t.total == t.compared + t.unclear + t.not_answered + t.not_in_research
    texts = [subject.narrative, *subject.alignment_points, *subject.difference_points]
    texts += [text for issue in subject.issues for text in (issue.explanation, issue.contest_detail)]
    for text in texts:
        assert EM_DASH not in text and "you should vote" not in text.lower()
    assert subject.narrative.endswith("The final decision is yours.")


LABELED = json.loads((FIXTURES / "expected_alignments.json").read_text(encoding="utf-8"))["cases"]


@pytest.mark.live
@pytest.mark.parametrize("case", LABELED, ids=lambda c: f"{c['profile'].removesuffix('.json')}-{c['contest_id']}")
async def test_live_hand_labeled_cases(case):
    """The real model against the hand-labeled set: every alignment must be one the labels accept."""
    if not os.environ.get("ANTHROPIC_API_KEY"):
        pytest.skip("ANTHROPIC_API_KEY is not set")
    contest_id = case["contest_id"]
    profile = json.loads((FIXTURES / case["profile"]).read_text(encoding="utf-8"))
    agent = ComparisonAgent(research=FakeResearch({contest_id: real_research(contest_id)}))
    result = await agent.compare(Profile.model_validate(profile), contest_id)
    (subject,) = result.subjects
    alignments = {issue.topic_id: issue.alignment for issue in subject.issues}
    assert list(alignments) == [issue["topic_id"] for issue in case["issues"]]
    misses = {
        issue["topic_id"]: (alignments[issue["topic_id"]], issue["acceptable"])
        for issue in case["issues"]
        if alignments[issue["topic_id"]] not in issue["acceptable"]
    }
    assert not misses, misses
    check_live_subject(subject)


# ---------------------------------------------------------------- concurrent requests, real API only


class CountingModel:
    """The real Anthropic client, wrapped only to count the calls that reach the API."""

    def __init__(self):
        self.inner = AnthropicComparisonModel()
        self.calls = 0

    async def create(self, **params):
        self.calls += 1
        return await self.inner.create(**params)


def real_agent(contest_id: str) -> tuple[ComparisonAgent, CountingModel]:
    if not os.environ.get("ANTHROPIC_API_KEY"):
        pytest.skip("ANTHROPIC_API_KEY is not set")
    model = CountingModel()
    return ComparisonAgent(research=FakeResearch({contest_id: real_research(contest_id)}), model=model), model


def fixture_profile(name: str) -> Profile:
    return Profile.model_validate(json.loads((FIXTURES / name).read_text(encoding="utf-8")))


@pytest.mark.live
async def test_live_concurrent_identical_requests_share_one_call():
    contest_id = "co-2026-amendment-87"
    agent, model = real_agent(contest_id)
    profile = fixture_profile("profile_fiscal_con_social_lib.json")
    results = await asyncio.gather(*(agent.compare(profile, contest_id) for _ in range(3)))
    assert model.calls == 1
    assert results[0] is results[1] is results[2]
    check_live_subject(results[0].subjects[0])

    later = await agent.compare(profile, contest_id)  # after the first finished: served from the cache
    assert later is results[0] and model.calls == 1


@pytest.mark.live
async def test_live_concurrent_different_profiles_make_separate_calls():
    contest_id = "co-2026-amendment-87"
    agent, model = real_agent(contest_id)
    first, second = (fixture_profile(name) for name in ("profile_fiscal_con_social_lib.json", "profile_fiscal_lib_social_con.json"))
    results = await asyncio.gather(agent.compare(first, contest_id), agent.compare(second, contest_id))
    assert model.calls == 2
    assert [r.profile_hash for r in results] == [first.profile_hash, second.profile_hash]
