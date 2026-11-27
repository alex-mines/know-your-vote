"""Real research results from the Research agent (Amendments 84 and 87, Proposition 134), built with the
election-day source cutoff. The first tests check that the fixtures load and that the claim index and topic
matching read them correctly. The rest run full comparisons with a fake model. Live judgments on the same files
are in test_comparison_live.py."""

import json

import pytest

from app.comparison import data
from app.comparison.agent import ComparisonAgent
from app.models import Profile
from app.research.models import ResearchResult
from tests.comparison.conftest import FIXTURES, FakeModel, FakeResearch, issue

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


# ---------------------------------------------------------------- full comparisons with the fake model


def raw(contest_id: str) -> dict:
    return json.loads((FIXTURES / f"{contest_id}.json").read_text(encoding="utf-8"))


def raw_claims(research: dict) -> dict[str, dict]:
    measure = research["measure"]
    claims = [c for section in data.MEASURE_SECTIONS for c in measure[section]]
    claims += [c for party in [*measure["supporters"], *measure["opponents"]] for c in party["claims"]]
    return {claim["id"]: claim for claim in claims}


def a87_answer(taxes_claims=("c1", "c2", "c5", "n1", "y2", "op9")) -> dict:
    return {"subjects": [{
        "subject_key": "co-2026-amendment-87",
        "issues": [
            issue("taxes_spending", [("s01", 2, "opposite"), ("s02", 2, "opposite"), ("s03", -2, "opposite")], list(taxes_claims),
                  "Replaces the flat 4.4% income tax with six graduated brackets",
                  "You strongly disagreed that higher incomes should pay a higher rate. The measure would add higher "
                  "rates above $500,000, so it differs from your answer."),
            issue("healthcare", [("s06", 1, "same"), ("s07", -1, "not_addressed")], ["c4", "a2"], "New revenue must go partly to health care"),
            issue("education", [("s08", 2, "same"), ("s09", -1, "not_addressed")], ["c4"], "New revenue must go partly to K-12 education"),
            issue("business_labor", [("s04", 1, "not_addressed"), ("s05", -1, "not_addressed")], ["c1", "b1", "op12"], "Business profits taxed at the new rates"),
        ],
        "alignment_points": ["The new revenue would go to schools and health care, where you want more public help."],
        "difference_points": ["The higher top rates differ from your answers on taxes."],
        "narrative": "Three topics could be compared for Amendment 87. Your answers differ on taxes and match on "
                     "health care and schools. The effect on businesses is unclear.",
    }]}


def a84_answer() -> dict:
    return {"subjects": [{
        "subject_key": "co-2026-amendment-84",
        "issues": [
            issue("taxes_spending", [("s01", 2, "not_addressed"), ("s02", 2, "not_addressed"), ("s03", -2, "not_addressed")], ["f1", "f2"], "Up to $2.7 million in added election costs"),
            issue("business_labor", [("s04", 1, "not_addressed"), ("s05", -1, "not_addressed")], ["f3"], "Business filing fees may rise"),
            issue("elections", [("s22", 0, "same")], ["s1", "y1", "aa5", "s5", "af5"],
                  "Mail voters would add four digits of an ID number",
                  "You were neutral on entering an ID number with a mail ballot. Sources disagree on how many "
                  "ballots could be set aside, and a neutral answer points neither way."),
        ],
        "alignment_points": [],
        "difference_points": [],
        "narrative": "No topic could be compared for Amendment 84; all three are unclear.",
    }]}


def p134_answer() -> dict:
    return {"subjects": [{
        "subject_key": "co-2026-proposition-134",
        "issues": [
            issue("taxes_spending", [("s01", 2, "not_addressed"), ("s02", 2, "not_addressed"), ("s03", -2, "not_addressed")], ["f1", "f3"], "Small, unknown added costs for schools"),
            issue("education", [("s08", 2, "not_addressed"), ("s09", -1, "not_addressed")], ["sm4", "sm5"], "Applies to school and college sports"),
            issue("gender_lgbtq", [("s16", -1, "opposite"), ("s17", 1, "not_addressed")], ["sm2", "y1"], "Teams set by biological sex",
                  "You disagreed that schools should set sports teams by sex assigned at birth. The measure would do "
                  "that, so it differs from your answer."),
        ],
        "alignment_points": [],
        "difference_points": ["The measure sets teams by biological sex, which differs from your answer."],
        "narrative": "One topic could be compared for Proposition 134, and two are unclear.",
    }]}


async def run(contest_id, profile_dict, *answers):
    model = FakeModel(*answers)
    agent = ComparisonAgent(research=FakeResearch({contest_id: raw(contest_id)}), model=model)
    return await agent.compare(Profile.model_validate(profile_dict), contest_id), model


def check_evidence_copied(result, contest_id):
    """Claims, sources, gaps, conflicts and balance come from the research unchanged."""
    research = raw(contest_id)
    out = result.model_dump(mode="json")
    stored = raw_claims(research)
    for claim in out["claims"]:
        assert claim == stored[claim["id"]]
    referenced = {c for s in out["subjects"] for i in s["issues"] for c in i["claim_ids"]}
    referenced |= {c for s in out["subjects"] for u in s["uncategorized"] for c in u["claim_ids"]}
    referenced |= {c for conflict in research["conflicts"] for c in conflict["claim_ids"]}
    assert {claim["id"] for claim in out["claims"]} == referenced
    sources = {source["id"]: source for source in research["sources"]}
    for source in out["sources"]:
        assert source == sources[source["id"]]
    cited = {c["source_id"] for claim in out["claims"] for c in claim["citations"]}
    assert {source["id"] for source in out["sources"]} == cited
    assert out["gaps"] == research["gaps"] and out["conflicts"] == research["conflicts"]
    assert out["balance"] == research["balance"]
    assert "overall" not in out and "outcome" not in out


def check_tally(subject):
    t = subject.tally
    assert t.compared == t.matches + t.differs + t.mixed
    assert t.total == t.compared + t.unclear + t.not_answered + t.not_in_research


async def test_real_amendment_87_full_comparison(profile_data):
    result, model = await run("co-2026-amendment-87", profile_data, a87_answer())
    assert result.status == "ok" and len(model.calls) == 1
    (subject,) = result.subjects
    assert [(i.topic_id, i.tier, i.alignment) for i in subject.issues] == [
        ("taxes_spending", 1, "differs"), ("healthcare", 2, "matches"), ("education", 2, "matches"),
        ("business_labor", None, "unclear"),
    ]
    assert subject.not_answered == [] and subject.not_in_research == ["abortion"] and subject.uncategorized == []
    t = subject.tally
    assert (t.total, t.compared, t.matches, t.differs, t.unclear, t.not_in_research) == (5, 3, 2, 1, 1, 1)
    check_tally(subject)
    assert subject.narrative.endswith("The final decision is yours.")
    check_evidence_copied(result, "co-2026-amendment-87")


async def test_real_amendment_87_conflict_needs_both_sides(profile_data):
    """Citing the Colorado Sun claim (y2) without Polis (op9) is rejected once; the retry cites both."""
    result, model = await run(
        "co-2026-amendment-87", profile_data, a87_answer(("c1", "c2", "y2")), a87_answer(("c1", "c2", "y2", "op9"))
    )
    assert len(model.calls) == 2
    assert "the claims op9, y2 conflict; cite all of them" in model.calls[1]["messages"][-1]["content"]
    taxes = result.subjects[0].issues[0]
    assert {"y2", "op9"} <= set(taxes.claim_ids)
    out_claims = {claim["id"] for claim in result.model_dump(mode="json")["claims"]}
    assert {"op9", "y2", "op10", "op11", "c6"} <= out_claims  # both conflicts, every side


async def test_real_amendment_87_model_sees_conflicts_but_not_private_fields(profile_data):
    _, model = await run("co-2026-amendment-87", profile_data, a87_answer())
    prompt = json.loads(model.prompt_text().split("<input>\n", 1)[1].rsplit("\n</input>", 1)[0])
    assert [c["claim_ids"] for c in prompt["conflicts"]] == [["op9", "y2"], ["op10", "op11", "c6"]]
    assert len(prompt["gaps"]) == 5
    text = model.prompt_text()
    assert '"location"' not in text and '"context"' not in text and profile_data["profile_hash"] not in text


async def test_real_amendment_84_neutral_only_topic_is_unclear(profile_data):
    result, _ = await run("co-2026-amendment-84", profile_data, a84_answer())
    (subject,) = result.subjects
    assert [(i.topic_id, i.tier) for i in subject.issues] == [
        ("taxes_spending", 1), ("business_labor", None), ("elections", None),
    ]
    elections = subject.issues[2]
    assert [(s.statement_id, s.stance) for s in elections.statements] == [("s22", 0)]
    assert subject.not_in_research == ["abortion"]
    t = subject.tally
    assert (t.total, t.compared, t.mixed, t.unclear, t.not_in_research) == (4, 0, 0, 3, 1)  # Neutral only: unclear
    check_tally(subject)
    check_evidence_copied(result, "co-2026-amendment-84")
    out_claims = {claim["id"]: claim for claim in result.model_dump(mode="json")["claims"]}
    assert out_claims["s5"]["text"].startswith("The Colorado County Clerks Association")  # the claim, not source s5


def make_unsure(profile: dict, topic_ids: list[str]) -> dict:
    """Mark topics Not sure: every statement null, unsure = true, tier null (SPEC.md 5.1)."""
    profile = json.loads(json.dumps(profile))
    statements = data.statements_by_id()
    for answer in profile["answers"]:
        if statements[answer["statement_id"]]["topic_id"] in topic_ids:
            answer["stance"] = None
    for topic in profile["topics"]:
        if topic["topic_id"] in topic_ids:
            topic.update(answered_count=0, stance=None, stance_label=None, unsure=True, tier=None)
    profile["top_issues"] = [t for t in profile["top_issues"] if t not in topic_ids]
    profile["importance_unsure"] = [t for t in profile["importance_unsure"] if t not in topic_ids]
    profile["not_sure"] = [t for t in data.topic_order() if t in topic_ids or t in profile["not_sure"]]
    return profile


async def test_real_amendment_84_unsure_elections_is_not_answered(profile_data):
    answer = a84_answer()
    answer["subjects"][0]["issues"] = answer["subjects"][0]["issues"][:2]
    result, _ = await run("co-2026-amendment-84", make_unsure(profile_data, ["elections"]), answer)
    (subject,) = result.subjects
    assert [i.topic_id for i in subject.issues] == ["taxes_spending", "business_labor"]
    assert subject.not_answered == ["elections"]
    assert all(s.stance is not None for i in subject.issues for s in i.statements)
    check_tally(subject)


async def test_real_amendment_87_all_unsure_makes_no_model_call(profile_data):
    profile = make_unsure(profile_data, ["taxes_spending", "business_labor", "healthcare", "education"])
    result, model = await run("co-2026-amendment-87", profile)
    (subject,) = result.subjects
    assert model.calls == [] and subject.issues == []
    assert subject.not_answered == ["taxes_spending", "business_labor", "healthcare", "education"]
    assert subject.not_in_research == ["abortion"]
    assert subject.tally.compared == 0 and subject.tally.total == 5
    check_tally(subject)
    check_evidence_copied(result, "co-2026-amendment-87")


async def test_real_proposition_134_full_comparison(profile_data):
    result, _ = await run("co-2026-proposition-134", profile_data, p134_answer())
    (subject,) = result.subjects
    assert [(i.topic_id, i.tier, i.alignment) for i in subject.issues] == [
        ("taxes_spending", 1, "unclear"), ("education", 2, "unclear"), ("gender_lgbtq", 4, "differs"),
    ]
    assert [(u.label, u.claim_ids) for u in subject.uncategorized] == [("What a yes vote does", ["y3"])]
    t = subject.tally
    assert (t.total, t.compared, t.differs, t.unclear, t.not_in_research, t.uncategorized) == (4, 1, 1, 2, 1, 1)
    check_tally(subject)
    check_evidence_copied(result, "co-2026-proposition-134")
    assert result.conflicts == []


@pytest.mark.parametrize("contest_id", REAL)
async def test_real_research_with_another_cutoff_needs_research(monkeypatch, profile_data, contest_id):
    monkeypatch.setenv("KYV_SOURCES_BEFORE", "2026-10-15")
    result, model = await run(contest_id, profile_data)
    assert result.status == "needs_research" and model.calls == []


# ---------------------------------------------------------------- hand-labeled set (expected_alignments.json)

LABELED = json.loads((FIXTURES / "expected_alignments.json").read_text(encoding="utf-8"))["cases"]


def case_id(case: dict) -> str:
    return f"{case['profile'].removesuffix('.json')}-{case['contest_id']}"


@pytest.mark.parametrize("case", LABELED, ids=case_id)
def test_labeled_case_matches_the_code_built_plan(case):
    """Topic order and the unknown lists are code-built, so the labels must agree with them exactly."""
    profile = Profile.model_validate(json.loads((FIXTURES / case["profile"]).read_text(encoding="utf-8")))
    view = data.profile_view(profile)
    (evidence,) = data.subject_evidence(real(case["contest_id"]))
    plan = data.plan_subject(evidence, view)
    assert plan.expected == [issue["topic_id"] for issue in case["issues"]]
    assert plan.not_answered == case["not_answered"]
    assert plan.not_in_research == case["not_in_research"]
    for label in case["issues"]:
        assert label["acceptable"] and set(label["acceptable"]) <= {"matches", "differs", "mixed", "unclear"}
        assert set(label["evidence"]) <= set(evidence.topics[label["topic_id"]])
        assert "\u2014" not in label["why"]


def test_labeled_set_covers_both_profiles_and_all_real_contests():
    assert {(case["profile"], case["contest_id"]) for case in LABELED} == {
        (profile, contest_id)
        for profile in ("profile_fiscal_con_social_lib.json", "profile_fiscal_lib_social_con.json")
        for contest_id in REAL
    }
