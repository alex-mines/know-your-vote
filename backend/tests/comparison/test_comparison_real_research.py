"""Real research results from the Research agent (Amendments 84 and 87, Proposition 134), built with the
election-day source cutoff. These tests check that the fixtures load and that the comparison's claim index and
topic matching read them correctly. Behavior tests against them build on the same fixtures."""

import json

import pytest

from app.comparison import data
from app.research.models import ResearchResult
from tests.comparison.conftest import FIXTURES

REAL = ["co-2026-amendment-84", "co-2026-amendment-87", "co-2026-proposition-134"]


def real(contest_id: str) -> ResearchResult:
    return ResearchResult.model_validate(json.loads((FIXTURES / f"{contest_id}.json").read_text(encoding="utf-8")))


@pytest.mark.parametrize("contest_id", REAL)
def test_real_research_is_compatible_with_the_default_cutoff(contest_id):
    research = real(contest_id)
    assert research.contest_id == contest_id and research.contest_type == "measure"
    assert research.sources_before == "2026-11-03" == data.configured_cutoff()
    assert research.outcome is None
    assert data.research_compatible(research.model_dump(mode="json"), data.configured_cutoff())


@pytest.mark.parametrize("contest_id", REAL)
def test_every_citation_and_conflict_resolves(contest_id):
    research = real(contest_id)
    index = data.claim_index(research)
    sources = {source.id for source in research.sources}
    cited = {c["source_id"] for indexed in index.values() for c in indexed.claim["citations"]}
    assert cited <= sources
    assert all(claim_id in index for conflict in research.conflicts for claim_id in conflict.claim_ids)


def test_amendment_87_topics_use_each_claims_own_tags():
    (subject,) = data.subject_evidence(real("co-2026-amendment-87"))
    assert subject.name == "Amendment 87: Graduated Income Tax"
    assert list(subject.topics) == ["taxes_spending", "business_labor", "education", "healthcare"]
    assert subject.topics["education"] == ["c4", "a2"] == subject.topics["healthcare"]
    assert subject.topics["business_labor"] == ["c1", "b1", "op12"]
    assert "sp1" not in subject.topics["taxes_spending"]  # untagged supporter claims are left out
    assert subject.uncategorized == []


def test_amendment_87_conflicts_cite_both_sides():
    research = real("co-2026-amendment-87")
    assert [c.claim_ids for c in research.conflicts] == [["op9", "y2"], ["op10", "op11", "c6"]]


def test_amendment_84_claim_ids_that_match_source_ids_stay_claims():
    """Claims s2, s4 and s5 share their IDs with sources. Claims and sources are separate namespaces."""
    research = real("co-2026-amendment-84")
    index = data.claim_index(research)
    assert {"s2", "s4", "s5"} <= set(index) & {source.id for source in research.sources}
    assert index["s5"].claim["text"].startswith("The Colorado County Clerks Association")
    (subject,) = data.subject_evidence(research)
    assert list(subject.topics) == ["elections", "taxes_spending", "business_labor"]
    assert subject.topics["business_labor"] == ["f3"]
    assert research.conflicts[0].claim_ids == ["aa5", "s5", "af5"]


def test_proposition_134_untagged_yes_effect_is_uncategorized():
    (subject,) = data.subject_evidence(real("co-2026-proposition-134"))
    assert list(subject.topics) == ["gender_lgbtq", "education", "taxes_spending"]
    assert [(entry.label, entry.claim_ids) for entry in subject.uncategorized] == [("What a yes vote does", ["y3"])]
    assert all("y3" not in claims for claims in subject.topics.values())
    assert all(claim_id not in claims for claims in subject.topics.values() for claim_id in ("op1", "sp1", "sp4"))
