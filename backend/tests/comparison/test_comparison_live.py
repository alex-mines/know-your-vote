"""One live comparison against the real model. Run with: cd backend && uv run --env-file .env pytest -m live"""

import json
import os

import pytest

from app.comparison.agent import EM_DASH, ComparisonAgent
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


@pytest.mark.live
@pytest.mark.parametrize(
    ("contest_id", "expected"),
    [
        # Proposal example 5: fiscally conservative, socially liberal vs. the graduated income tax.
        ("co-2026-amendment-87", {"taxes_spending": {"differs"}, "education": {"matches"}, "healthcare": {"matches"}}),
        # The voter disagreed that teams should be set by sex assigned at birth (s16 = -1).
        ("co-2026-proposition-134", {"gender_lgbtq": {"differs"}}),
        # A Neutral (0) answer on mail ballot ID numbers: compared, but no direction to match or differ.
        ("co-2026-amendment-84", {"elections": {"mixed", "unclear"}}),
    ],
)
async def test_live_real_research(profile_data, contest_id, expected):
    if not os.environ.get("ANTHROPIC_API_KEY"):
        pytest.skip("ANTHROPIC_API_KEY is not set")
    agent = ComparisonAgent(research=FakeResearch({contest_id: real_research(contest_id)}))
    result = await agent.compare(Profile.model_validate(profile_data), contest_id)
    (subject,) = result.subjects
    alignments = {issue.topic_id: issue.alignment for issue in subject.issues}
    for topic_id, allowed in expected.items():
        assert alignments[topic_id] in allowed, (topic_id, alignments, subject.issues)
    check_live_subject(subject)
