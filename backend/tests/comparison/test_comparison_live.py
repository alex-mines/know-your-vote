"""One live comparison against the real model. Run with: cd backend && uv run --env-file .env pytest -m live"""

import os

import pytest

from app.comparison.agent import EM_DASH, ComparisonAgent
from app.models import Profile
from tests.comparison.conftest import AMENDMENT, FakeResearch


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
