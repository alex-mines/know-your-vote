import pytest
from pydantic import TypeAdapter, ValidationError

from app.comparison.schemas import ComparisonResult, Issue, Subject, Submission, Tally, UncategorizedEntry
from app.research.models import strict_schema

RESULT = TypeAdapter(ComparisonResult)


def issue(topic_id: str, tier: int, alignment: str) -> Issue:
    return Issue(
        topic_id=topic_id,
        tier=tier,
        statements=[{"statement_id": "s03", "stance": -2}],
        contest_detail="Replaces the flat income tax with graduated rates",
        alignment=alignment,
        explanation="Your answer differs from what the measure would do.",
        claim_ids=["c4"],
    )


def subject(**overrides) -> dict:
    issues = [issue("taxes_spending", 1, "differs"), issue("education", 2, "matches"), issue("healthcare", 2, "matches")]
    uncategorized = [UncategorizedEntry(label="Summary", claim_ids=["c9"])]
    data = {
        "name": "Amendment 87",
        "kind": "measure",
        "tally": Tally.from_lists(issues, ["energy_climate"], ["abortion"], uncategorized),
        "issues": issues,
        "alignment_points": [],
        "difference_points": [],
        "not_answered": ["energy_climate"],
        "not_in_research": ["abortion"],
        "uncategorized": uncategorized,
        "narrative": "Three topics could be compared. The final decision is yours.",
    }
    return data | overrides


def test_tally_from_lists_matches_the_spec_example():
    tally = Subject(**subject()).tally
    assert (tally.total, tally.compared, tally.matches, tally.differs) == (5, 3, 2, 1)
    assert (tally.not_answered, tally.not_in_research, tally.uncategorized) == (1, 1, 1)


def test_tally_invariant_is_enforced():
    with pytest.raises(ValidationError):
        Tally(total=4, compared=3, matches=2, differs=1, mixed=0, unclear=0, not_answered=1, not_in_research=1, uncategorized=0)


def test_subject_rejects_a_tally_that_disagrees_with_the_lists():
    wrong = Tally(total=2, compared=1, matches=1, differs=0, mixed=0, unclear=0, not_answered=1, not_in_research=0, uncategorized=0)
    with pytest.raises(ValidationError):
        Subject(**subject(tally=wrong))


def test_subject_rejects_issues_out_of_tier_order():
    data = subject()
    data["issues"] = list(reversed(data["issues"]))
    with pytest.raises(ValidationError):
        Subject(**data)


def test_importance_not_stated_issues_are_compared_and_listed_last():
    data = subject()
    data["issues"] = data["issues"] + [issue("guns", None, "matches")]
    data["tally"] = Tally.from_lists(data["issues"], data["not_answered"], data["not_in_research"], data["uncategorized"])
    result = Subject(**data)
    assert result.issues[-1].tier is None
    assert result.tally.compared == 4

    data["issues"] = [data["issues"][-1], *data["issues"][:-1]]
    with pytest.raises(ValidationError):
        Subject(**data)


def test_candidate_id_only_on_candidate_subjects():
    with pytest.raises(ValidationError):
        Subject(**subject(candidate_id="c-1"))
    with pytest.raises(ValidationError):
        Subject(**subject(kind="candidate"))
    assert "candidate_id" not in Subject(**subject()).model_dump()


def test_needs_statuses_carry_only_status_and_contest_id():
    assert RESULT.validate_python({"status": "needs_profile", "contest_id": "co-2026-us-senate"}).status == "needs_profile"
    with pytest.raises(ValidationError):
        RESULT.validate_python({"status": "needs_research", "contest_id": "x", "subjects": []})


def test_no_verdict_or_score_fields():
    schema = RESULT.json_schema()
    fields = set()
    for definition in [schema, *schema.get("$defs", {}).values()]:
        fields |= set(definition.get("properties", {}))
    assert {"subjects", "tally", "issues"} <= fields
    for banned in ("overall", "verdict", "score", "weight", "percentage", "match_score"):
        assert banned not in fields


def test_submission_schema_is_strict_tool_compatible():
    schema = strict_schema(Submission)
    assert schema["additionalProperties"] is False
    assert "tally" not in schema["properties"]["subjects"]["items"]["properties"]
