"""Comparison agent tests. Numbers refer to Instructions.md, "Testing"."""

import copy
import json

import pytest

from app.comparison import data
from app.comparison.agent import (
    COMPARISON_FAILED,
    ComparisonAgent,
    ComparisonCache,
    ComparisonError,
    check_submission,
    derive_alignment,
    relation_for,
)
from app.comparison.schemas import ComparisonNeeds, ComparisonOk
from app.models import Profile
from app.research.models import ResearchResult
from app.research.service import ServiceError
from tests.comparison.conftest import (
    AMENDMENT,
    LEE,
    ORTIZ,
    RIVERA,
    SENATE,
    FakeModel,
    FakeResearch,
    amendment_answer,
    issue,
    senate_answer,
)



def agent_for(results: dict, *answers, cache=None) -> tuple[ComparisonAgent, FakeResearch, FakeModel]:
    research, model = FakeResearch(results), FakeModel(*answers)
    return ComparisonAgent(research=research, model=model, cache=cache), research, model


def checked(research_data: dict, profile_data: dict, answer: dict) -> list[str]:
    """The validation errors for one model answer."""
    research = ResearchResult.model_validate(research_data)
    view = data.profile_view(Profile.model_validate(profile_data))
    plans = [data.plan_subject(e, view) for e in data.subject_evidence(research)]
    return check_submission(json.dumps(answer), plans, view, research)[1]


def subject_of(result: ComparisonOk, key: str):
    return next(s for s in result.subjects if (s.candidate_id or result.contest_id) == key)


# ---------------------------------------------------------------- 1. Amendment 87


async def test_amendment_87_matches_proposal_example(profile_data, amendment):
    agent, _, model = agent_for({AMENDMENT: amendment}, amendment_answer())
    result = await agent.compare(Profile.model_validate(profile_data), AMENDMENT)

    assert isinstance(result, ComparisonOk)
    (subject,) = result.subjects
    alignments = {i.topic_id: i.alignment for i in subject.issues}
    assert alignments == {"taxes_spending": "differs", "healthcare": "matches", "education": "matches"}
    assert subject.narrative.endswith("The final decision is yours.")
    assert subject.tally.model_dump() == {
        "total": 5, "compared": 3, "matches": 2, "differs": 1, "mixed": 0, "unclear": 0,
        "not_answered": 1, "not_in_research": 1, "uncategorized": 1,
    }
    assert subject.not_answered == ["energy_climate"]
    assert subject.not_in_research == ["abortion"]
    assert subject.name == "Amendment 87" and subject.kind == "measure" and subject.candidate_id is None
    assert len(model.calls) == 1


# ---------------------------------------------------------------- 2, 12. Not sure, Neutral and the two unknowns


async def test_unsure_topic_is_listed_not_compared_and_neutral_is_compared(profile_data, senate):
    agent, _, _ = agent_for({SENATE: senate}, senate_answer())
    result = await agent.compare(Profile.model_validate(profile_data), SENATE)

    rivera, lee = subject_of(result, RIVERA), subject_of(result, LEE)
    assert "energy_climate" in rivera.not_answered
    assert "energy_climate" not in [i.topic_id for i in rivera.issues]
    assert "energy_climate" not in rivera.not_in_research
    immigration = next(i for i in lee.issues if i.topic_id == "immigration")
    assert [s.stance for s in immigration.statements] == [0, 0]  # Neutral is a real answer and is compared
    assert lee.not_in_research == ["abortion"] and "abortion" not in lee.not_answered
    for subject in result.subjects:
        for item in subject.issues:
            assert all(s.stance is not None for s in item.statements)


def test_not_sure_statement_cannot_be_cited(profile_data, senate):
    answer = senate_answer()
    answer["subjects"][0]["issues"][0]["statements"].append({"statement_id": "s14", "position": "supports"})
    assert any("s14 belongs to another topic" in e for e in checked(senate, profile_data, answer))


async def test_importance_not_stated_topic_is_compared_and_listed_last(profile_data, amendment):
    amendment["measure"]["opponents"][0]["claims"][0]["topic_ids"] = ["business_labor"]
    answer = amendment_answer()
    answer["subjects"][0]["issues"].insert(0, issue("business_labor", [("s04", "opposes"), ("s05", "not_addressed")], ["m13"]))
    agent, _, model = agent_for({AMENDMENT: amendment}, answer)
    result = await agent.compare(Profile.model_validate(profile_data), AMENDMENT)

    (subject,) = result.subjects
    assert [(i.topic_id, i.tier) for i in subject.issues] == [
        ("taxes_spending", 1), ("healthcare", 2), ("education", 2), ("business_labor", None),
    ]
    assert subject.tally.compared == 4
    assert "business_labor" not in subject.not_answered
    assert '"importance": "not stated"' in model.prompt_text()


# ---------------------------------------------------------------- 3, 15, 16. Rejected references and text


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (lambda a: a["subjects"][0]["issues"][0]["claim_ids"].append("zz9"), "claim zz9 is not in the claims"),
        (lambda a: a["subjects"][0]["issues"][0]["claim_ids"].append("m6"), "claim m6 is not in the claims"),
        (lambda a: a["subjects"][0]["issues"].append(issue("guns", [("s15", "opposes")], ["m1"])), "not listed for this subject"),
        (lambda a: a["subjects"][0]["issues"].pop(), "missing issues for topics healthcare"),
        (lambda a: a["subjects"][0].update(subject_key="co-2026-us-senate--nobody"), "Unknown subject_key"),
        (lambda a: a["subjects"].append(copy.deepcopy(a["subjects"][0])), "appears more than once"),
        (lambda a: a["subjects"][0]["issues"][0]["statements"].append({"statement_id": "s99", "position": "supports"}), "unknown statement s99"),
        (lambda a: a["subjects"][0]["issues"][0]["statements"].append({"statement_id": "s10", "position": "supports"}), "s10 belongs to another topic"),
        (lambda a: a["subjects"][0]["issues"][0]["statements"].__setitem__(2, {"statement_id": "s03", "stance": -2, "position": "supports"}), "statements.2.stance: Extra inputs"),
        (lambda a: a["subjects"][0]["issues"][0]["statements"].clear(), "at least one statement"),
        (lambda a: a["subjects"][0]["issues"][0].update(claim_ids=["m1", "m4"]), "conflict; cite all of them"),
        (lambda a: a["subjects"][0].update(narrative="You should vote yes. The final decision is yours."), "you should vote"),
        (lambda a: a["subjects"][0].update(narrative="Overall this leans yes for you."), "leans yes"),
        (lambda a: a["subjects"][0]["difference_points"].append("Taxes rise \u2014 a lot."), "em dash"),
        (lambda a: a["subjects"][0]["issues"][0].update(explanation="See https://example.com"), "URLs"),
        (lambda a: a["subjects"][0]["issues"][0]["statements"].pop(0), "judge every answered statement of this topic; missing s01"),
        (lambda a: a["subjects"][0]["issues"][0]["statements"].append(dict(a["subjects"][0]["issues"][0]["statements"][0])),
         "statement s01 is listed more than once"),
        (lambda a: a["subjects"][0]["issues"][0]["statements"][0].update(position="partly"), "position"),
        (lambda a: a["subjects"][0]["issues"][0].update(alignment="differs"), "alignment"),
        (lambda a: a["subjects"][0]["issues"][0].update(explanation="Your answer on s03 differs (m1, m2)."), "remove the IDs m1, m2, s03"),
        (lambda a: a["subjects"][0].update(narrative="Taxes differ, see claim m4. The final decision is yours."), "remove the IDs m4"),
    ],
)
def test_invalid_submission_is_rejected(profile_data, amendment, change, message):
    answer = amendment_answer()
    change(answer)
    errors = checked(amendment, profile_data, answer)
    assert any(message in e for e in errors), errors


def test_unanswered_statement_is_rejected(profile_data, amendment):
    profile_data["answers"][2]["stance"] = None  # s03 skipped (Not sure)
    errors = checked(amendment, profile_data, amendment_answer())
    assert any("s03 was not answered" in e for e in errors)


def test_unknown_candidate_and_extra_fields_are_rejected(profile_data, senate):
    answer = senate_answer()
    answer["subjects"][1]["subject_key"] = ORTIZ  # Ortiz has no comparable topic, so the model may not write one
    assert any(f"Unknown subject_key {ORTIZ}" in e for e in checked(senate, profile_data, answer))
    answer = senate_answer()
    answer["subjects"][0]["tally"] = {"total": 99}
    assert checked(senate, profile_data, answer)


def test_valid_submissions_pass(profile_data, amendment, senate):
    assert checked(amendment, profile_data, amendment_answer()) == []
    assert checked(senate, profile_data, senate_answer()) == []


# ---------------------------------------------------------------- 4, 5. needs_research, needs_profile, unknown contest


async def test_missing_research_is_needs_research_without_model_or_build(profile_data):
    agent, research, model = agent_for({})
    result = await agent.compare(Profile.model_validate(profile_data), AMENDMENT)
    assert result.model_dump() == {"status": "needs_research", "contest_id": AMENDMENT}
    assert model.calls == []
    assert research.calls == [{"contest_id": AMENDMENT, "cached_only": True, "allow_build": False}]


async def test_old_schema_research_is_needs_research(profile_data, amendment):
    amendment["schema_version"] = 1
    agent, _, model = agent_for({AMENDMENT: amendment})
    result = await agent.compare(Profile.model_validate(profile_data), AMENDMENT)
    assert result.status == "needs_research" and model.calls == []


async def test_unknown_contest_raises_unknown_contest(profile_data):
    agent, _, model = agent_for({})
    with pytest.raises(ServiceError) as raised:
        await agent.compare(Profile.model_validate(profile_data), "co-2026-nothing")
    assert raised.value.code == "UNKNOWN_CONTEST" and raised.value.status == 404
    assert model.calls == []


async def test_no_profile_is_needs_profile(amendment):
    agent, research, model = agent_for({AMENDMENT: amendment})
    result = await agent.compare(None, AMENDMENT)
    assert result.model_dump() == {"status": "needs_profile", "contest_id": AMENDMENT}
    assert model.calls == [] and research.calls == []


# ---------------------------------------------------------------- 6. Nothing comparable


async def test_every_topic_unsure_makes_no_model_call(profile_data, amendment):
    for answer in profile_data["answers"]:
        answer["stance"] = None
    for topic in profile_data["topics"]:
        topic.update(answered_count=0, stance=None, stance_label=None, unsure=True, tier=None)
    profile_data.update(top_issues=[], importance_unsure=[], not_sure=[t["topic_id"] for t in profile_data["topics"]])
    agent, _, model = agent_for({AMENDMENT: amendment})
    result = await agent.compare(Profile.model_validate(profile_data), AMENDMENT)

    (subject,) = result.subjects
    assert result.status == "ok" and model.calls == []
    assert subject.issues == [] and subject.tally.compared == 0
    assert subject.not_answered == ["taxes_spending", "healthcare", "education", "energy_climate"]
    assert subject.narrative.endswith("The final decision is yours.")


# ---------------------------------------------------------------- 7, 16. Conflicts, claims and sources


async def test_conflict_is_reported_with_both_sides_and_claims_copied_unchanged(profile_data, amendment):
    agent, _, model = agent_for({AMENDMENT: amendment}, amendment_answer())
    result = await agent.compare(Profile.model_validate(profile_data), AMENDMENT)

    assert [c.model_dump() for c in result.conflicts] == amendment["conflicts"]
    taxes = result.subjects[0].issues[0]
    assert {"m4", "m5"} <= set(taxes.claim_ids)
    claims = {c.id: c.model_dump() for c in result.claims}
    stored = {c["id"]: c for section in ("summary", "fiscal_impact", "yes_effect") for c in amendment["measure"][section]}
    for claim_id in ("m1", "m2", "m4", "m5", "m9"):
        assert claims[claim_id] == stored[claim_id]
    assert [s.model_dump() for s in result.sources] == [s for s in amendment["sources"] if s["id"] in {"src1", "src2", "src3"}]
    assert [g.model_dump() for g in result.gaps] == amendment["gaps"]
    assert result.balance.model_dump() == amendment["balance"]
    assert '"First-year revenue estimate"' in model.prompt_text()


def test_measure_claims_match_only_their_own_topics(amendment):
    research = ResearchResult.model_validate(amendment)
    (subject,) = data.subject_evidence(research)
    assert subject.topics == {
        "taxes_spending": ["m1", "m2", "m3", "m4", "m5", "m11"],
        "education": ["m6", "m8"],
        "healthcare": ["m7"],
        "energy_climate": ["m10"],
    }
    index = data.claim_index(research)
    assert {"m12", "m13"} <= set(index)  # supporter and opponent claims resolve by ID


# ---------------------------------------------------------------- 8, 9, 11. Candidate race, uncategorized, tally


async def test_senate_race_has_one_subject_per_candidate_in_research_order(profile_data, senate):
    agent, _, model = agent_for({SENATE: senate}, senate_answer())
    result = await agent.compare(Profile.model_validate(profile_data), SENATE)

    assert [(s.name, s.candidate_id, s.kind) for s in result.subjects] == [
        ("Alex Rivera", RIVERA, "candidate"), ("Jordan Lee", LEE, "candidate"), ("Sam Ortiz", ORTIZ, "candidate"),
    ]
    tallies = [(s.tally.total, s.tally.compared, s.tally.not_answered, s.tally.not_in_research) for s in result.subjects]
    assert tallies == [(3, 2, 1, 0), (3, 1, 0, 1), (2, 0, 0, 2)]
    ortiz = subject_of(result, ORTIZ)
    assert ortiz.issues == [] and ortiz.not_in_research == ["taxes_spending", "abortion"]
    assert "None of your answered topics could be compared with Sam Ortiz." in ortiz.narrative
    assert len(model.calls) == 1
    prompt = model.prompt_text()
    assert RIVERA in prompt and LEE in prompt and ORTIZ not in prompt


async def test_uncategorized_entries(profile_data, amendment, senate):
    agent, _, _ = agent_for({SENATE: senate, AMENDMENT: amendment}, senate_answer(), amendment_answer())
    race = await agent.compare(Profile.model_validate(profile_data), SENATE)
    measure = await agent.compare(Profile.model_validate(profile_data), AMENDMENT)

    rivera = subject_of(race, RIVERA)
    assert [e.model_dump() for e in rivera.uncategorized] == [{"label": "Veterans", "claim_ids": ["r4"]}]
    assert rivera.tally.uncategorized == 1 and rivera.tally.total == 3
    assert all(not s.uncategorized for s in race.subjects if s.candidate_id != RIVERA)  # bios never listed
    assert "r4" in {c.id for c in race.claims} and "r0" not in {c.id for c in race.claims}
    assert [e.model_dump() for e in measure.subjects[0].uncategorized] == [{"label": "Summary", "claim_ids": ["m9"]}]


async def test_tally_invariants_hold_for_every_subject(profile_data, amendment, senate):
    agent, _, _ = agent_for({SENATE: senate, AMENDMENT: amendment}, senate_answer(), amendment_answer())
    for contest_id in (SENATE, AMENDMENT):
        result = await agent.compare(Profile.model_validate(profile_data), contest_id)
        for subject in result.subjects:
            t = subject.tally
            assert t.compared == t.matches + t.differs + t.mixed
            assert t.total == t.compared + t.unclear + t.not_answered + t.not_in_research
            assert t.uncategorized == len(subject.uncategorized)


async def test_model_supplied_tally_never_reaches_the_output(profile_data, amendment):
    bad = amendment_answer()
    bad["subjects"][0]["tally"] = {"total": 99, "compared": 99}
    agent, _, model = agent_for({AMENDMENT: amendment}, bad, amendment_answer())
    result = await agent.compare(Profile.model_validate(profile_data), AMENDMENT)
    assert result.subjects[0].tally.total == 5 and len(model.calls) == 2


# ---------------------------------------------------------------- 10, 13. Order, no score, no verdict


async def test_issue_order_and_no_score_or_verdict_fields(profile_data, amendment):
    agent, _, _ = agent_for({AMENDMENT: amendment}, amendment_answer())
    result = await agent.compare(Profile.model_validate(profile_data), AMENDMENT)
    assert [i.tier for i in result.subjects[0].issues] == [1, 2, 2]
    assert [i.topic_id for i in result.subjects[0].issues] == ["taxes_spending", "healthcare", "education"]

    keys: set[str] = set()

    def walk(node):
        if isinstance(node, dict):
            keys.update(node)
            for value in node.values():
                walk(value)
        elif isinstance(node, list):
            for value in node:
                walk(value)

    walk(result.model_dump())
    assert not keys & {"overall", "verdict", "score", "weight", "percentage", "match_score", "importance"}


async def test_narrative_gets_the_closing_line(profile_data, amendment):
    answer = amendment_answer()
    answer["subjects"][0]["narrative"] = "Three topics could be compared for Amendment 87."
    agent, _, _ = agent_for({AMENDMENT: amendment}, answer)
    result = await agent.compare(Profile.model_validate(profile_data), AMENDMENT)
    assert result.subjects[0].narrative == "Three topics could be compared for Amendment 87. The final decision is yours."


# ---------------------------------------------------------------- 14. Privacy of the model input


async def test_model_input_never_contains_location_context_or_party(profile_data, senate):
    agent, _, model = agent_for({SENATE: senate}, senate_answer())
    await agent.compare(Profile.model_validate(profile_data), SENATE)
    params = model.calls[0]
    sent = json.dumps({"system": params["system"], "messages": params["messages"]})
    for private in ("Jefferson", "08059", "county", "districts", "first_time_colorado_voter", "geocoded_at",
                    "2026-11-15T12:00", "Democratic", "Republican", "Libertarian", profile_data["profile_hash"]):
        assert private not in sent
    assert "Leans conservative" in sent and "Leans liberal" in sent


# ---------------------------------------------------------------- 18. One call, at most one retry


async def test_invalid_answer_gets_one_retry_with_the_errors(profile_data, amendment):
    bad = amendment_answer()
    bad["subjects"][0]["issues"][0]["claim_ids"] = ["zz9"]
    agent, _, model = agent_for({AMENDMENT: amendment}, bad, amendment_answer())
    result = await agent.compare(Profile.model_validate(profile_data), AMENDMENT)

    assert result.status == "ok" and len(model.calls) == 2
    retry = model.calls[1]["messages"][-1]["content"]
    assert "claim zz9 is not in the claims" in retry


async def test_two_invalid_answers_fail_clearly(profile_data, amendment):
    agent, _, model = agent_for({AMENDMENT: amendment}, "not json", "still not json", amendment_answer())
    with pytest.raises(ComparisonError) as raised:
        await agent.compare(Profile.model_validate(profile_data), AMENDMENT)
    assert raised.value.code == COMPARISON_FAILED and len(model.calls) == 2


async def test_request_uses_structured_output_and_configured_model(profile_data, amendment):
    agent, _, model = agent_for({AMENDMENT: amendment}, amendment_answer())
    await agent.compare(Profile.model_validate(profile_data), AMENDMENT)
    params = model.calls[0]
    assert params["model"] == "claude-sonnet-5-5"
    assert params["output_config"]["format"]["type"] == "json_schema"
    assert "tool_choice" not in params and "tools" not in params


# ---------------------------------------------------------------- 19, 20. Source cutoff and cache


@pytest.mark.parametrize(
    ("setting", "stored", "status"),
    [
        (None, "2026-11-03", "ok"),  # default cutoff (election day), matching
        (None, None, "needs_research"),
        (None, "missing", "needs_research"),  # an older schema v2 build without the field
        (None, "2026-12-01", "needs_research"),
        ("2026-10-15", "2026-10-15", "ok"),  # custom date
        ("2026-10-15", "2026-11-03", "needs_research"),
        ("off", None, "ok"),  # off: only results built without a cutoff, as in ResearchService
        ("off", "missing", "ok"),
        ("off", "2026-11-03", "needs_research"),
    ],
)
async def test_cutoff_compatibility(monkeypatch, profile_data, amendment, setting, stored, status):
    if setting is not None:
        monkeypatch.setenv("KYV_SOURCES_BEFORE", setting)
    if stored == "missing":
        amendment.pop("sources_before")
    else:
        amendment["sources_before"] = stored
    agent, research, model = agent_for({AMENDMENT: amendment}, amendment_answer())
    result = await agent.compare(Profile.model_validate(profile_data), AMENDMENT)
    assert result.status == status
    assert research.calls[0]["allow_build"] is False
    if status == "needs_research":
        assert model.calls == []


def test_configured_cutoff_reads_the_research_setting(monkeypatch):
    assert data.configured_cutoff() == "2026-11-03"
    monkeypatch.setenv("KYV_SOURCES_BEFORE", "2026-10-15")
    assert data.configured_cutoff() == "2026-10-15"
    monkeypatch.setenv("KYV_SOURCES_BEFORE", "off")
    assert data.configured_cutoff() is None


async def test_cache_hit_makes_no_second_model_call(profile_data, amendment):
    agent, _, model = agent_for({AMENDMENT: amendment}, amendment_answer())
    first = await agent.compare(Profile.model_validate(profile_data), AMENDMENT)
    second = await agent.compare(Profile.model_validate(profile_data), AMENDMENT)
    assert second is first and len(model.calls) == 1


async def test_profile_edit_invalidates_the_cache(profile_data, amendment):
    agent, _, model = agent_for({AMENDMENT: amendment}, amendment_answer(), amendment_answer())
    await agent.compare(Profile.model_validate(profile_data), AMENDMENT)
    edited = copy.deepcopy(profile_data)
    edited["answers"][7]["stance"] = 1  # s08
    edited["profile_hash"] = "b" * 64
    await agent.compare(Profile.model_validate(edited), AMENDMENT)
    assert len(model.calls) == 2


async def test_cutoff_change_invalidates_a_cached_comparison(monkeypatch, profile_data, amendment):
    agent, _, model = agent_for({AMENDMENT: amendment}, amendment_answer())
    assert (await agent.compare(Profile.model_validate(profile_data), AMENDMENT)).status == "ok"

    monkeypatch.setenv("KYV_SOURCES_BEFORE", "2026-10-15")  # compatibility is checked before the cache
    result = await agent.compare(Profile.model_validate(profile_data), AMENDMENT)
    assert isinstance(result, ComparisonNeeds) and result.status == "needs_research"
    assert len(model.calls) == 1


async def test_forged_profile_hash_does_not_reuse_another_result(profile_data, amendment):
    agent, _, model = agent_for({AMENDMENT: amendment}, amendment_answer(), amendment_answer())
    await agent.compare(Profile.model_validate(profile_data), AMENDMENT)
    forged = copy.deepcopy(profile_data)
    forged["answers"][5]["stance"] = 2  # s06, same profile_hash
    await agent.compare(Profile.model_validate(forged), AMENDMENT)
    assert len(model.calls) == 2


def test_cache_is_bounded():
    cache = ComparisonCache(maxsize=2)
    for key in ("a", "b", "c"):
        cache.put((key,), object())
    assert len(cache) == 2 and cache.get(("a",)) is None


# ---------------------------------------------------------------- 21. outcome null


def test_research_fixtures_have_no_outcome(amendment, senate):
    assert amendment["outcome"] is None and senate["outcome"] is None


# ---------------------------------------------------------------- statement-level judgments


@pytest.mark.parametrize(
    ("position", "stance", "relation"),
    [
        ("supports", 2, "same"), ("supports", 1, "same"), ("supports", -1, "opposite"), ("supports", -2, "opposite"),
        ("opposes", 2, "opposite"), ("opposes", -2, "same"),
        ("both", 2, "both"), ("both", -1, "both"),
        ("not_addressed", 2, "not_addressed"), ("not_addressed", -2, "not_addressed"),
        ("supports", 0, None), ("opposes", 0, None), ("both", 0, None),  # Neutral points neither way
    ],
)
def test_relation_combines_the_model_position_with_the_profile_stance(position, stance, relation):
    assert relation_for(position, stance) == relation


@pytest.mark.parametrize(
    ("relations", "alignment"),
    [
        (["same"], "matches"),
        (["same", "same"], "matches"),
        (["opposite", "opposite"], "differs"),
        (["same", "opposite"], "mixed"),
        (["both"], "mixed"),
        (["same", "not_addressed"], "matches"),  # an answer the research does not address never counts
        (["opposite", "not_addressed"], "differs"),
        (["not_addressed", "not_addressed"], "unclear"),
        ([None], "unclear"),  # only a Neutral answer
        ([None, "same"], "matches"),
        ([None, None], "unclear"),
    ],
)
def test_alignment_is_derived_from_the_relations(relations, alignment):
    assert derive_alignment([(f"s{i:02d}", 1, r) for i, r in enumerate(relations, 1)]) == alignment


async def test_one_judgment_gives_mirror_results_for_opposite_voters(profile_data, amendment):
    """The model judges the statement, not the voter, so flipping every stance flips matches and differs."""
    flipped = copy.deepcopy(profile_data)
    for answer in flipped["answers"]:
        if answer["stance"] is not None:
            answer["stance"] = -answer["stance"]
    flipped["profile_hash"] = "f" * 64
    agent, _, _ = agent_for({AMENDMENT: amendment}, amendment_answer(), amendment_answer())
    original = (await agent.compare(Profile.model_validate(profile_data), AMENDMENT)).subjects[0]
    mirror = (await agent.compare(Profile.model_validate(flipped), AMENDMENT)).subjects[0]
    swap = {"matches": "differs", "differs": "matches", "mixed": "mixed", "unclear": "unclear"}
    assert [(i.topic_id, swap[i.alignment]) for i in original.issues] == [(i.topic_id, i.alignment) for i in mirror.issues]
    assert [s.stance for s in mirror.issues[0].statements] == [-s.stance for s in original.issues[0].statements]


async def test_output_statements_are_the_answers_the_alignment_rests_on(profile_data, amendment):
    agent, _, _ = agent_for({AMENDMENT: amendment}, amendment_answer())
    (subject,) = (await agent.compare(Profile.model_validate(profile_data), AMENDMENT)).subjects
    by_topic = {i.topic_id: [(s.statement_id, s.stance) for s in i.statements] for i in subject.issues}
    assert by_topic["taxes_spending"] == [("s01", 2), ("s02", 2), ("s03", -2)]
    assert by_topic["education"] == [("s08", 2)]  # s09 (vouchers) was not addressed
    assert by_topic["healthcare"] == [("s06", 1)]


async def test_an_unclear_issue_keeps_the_answers_it_starts_from(profile_data, senate):
    agent, _, _ = agent_for({SENATE: senate}, senate_answer())
    result = await agent.compare(Profile.model_validate(profile_data), SENATE)
    immigration = next(i for i in subject_of(result, LEE).issues if i.topic_id == "immigration")
    assert immigration.alignment == "unclear"  # both answers Neutral
    assert [(s.statement_id, s.stance) for s in immigration.statements] == [("s12", 0), ("s13", 0)]


async def test_ids_in_text_are_rejected_then_fixed_on_retry(profile_data, amendment):
    leaky = amendment_answer()
    leaky["subjects"][0]["issues"][0]["explanation"] = "You disagreed on s03, and the measure adds brackets (m1)."
    agent, _, model = agent_for({AMENDMENT: amendment}, leaky, amendment_answer())
    result = await agent.compare(Profile.model_validate(profile_data), AMENDMENT)
    assert len(model.calls) == 2 and "remove the IDs m1, s03" in model.calls[1]["messages"][-1]["content"]
    assert "s03" not in result.subjects[0].issues[0].explanation


def test_id_check_ignores_ordinary_words_and_numbers(profile_data, amendment):
    answer = amendment_answer()
    answer["subjects"][0]["issues"][0]["explanation"] = (
        "You strongly disagreed with higher rates. Rates would reach 8.4% above $500,000 in 2027, for K-12 too."
    )
    assert checked(amendment, profile_data, answer) == []
