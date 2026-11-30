"""ResearchResult and ResearchDraft (RESEARCH_SPEC.md section 5).

ResearchDraft is what the model writes, through the strict `submit_result` tool. ResearchResult is what the
backend stores and serves: the draft after verification, plus the fields only code sets (verified flags,
sources with leans, balance, build metadata).

The draft classes have no defaults and no length or count constraints, so their JSON Schema stays inside
what strict tool use accepts. Lengths and counts are enforced in code (verify.py), where a failure can be
reported back to the model instead of rejected by the grammar.
"""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

SCHEMA_VERSION = 2  # 2: candidate_id on candidates, topic_ids on measure claims

SourceKind = Literal["official", "nonpartisan_reference", "campaign", "news", "advocacy", "other"]
Lean = Literal["left", "lean_left", "center", "lean_right", "right", "unrated"]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


# ---------------------------------------------------------------- draft (written by the model)


class DraftCitation(_Strict):
    source_id: str
    quote: str


class DraftClaim(_Strict):
    id: str
    text: str
    citations: list[DraftCitation]


class DraftMeasureClaim(DraftClaim):
    """A claim in a measure section. Tagged with survey topics so the comparison agent can match each claim
    against the voter's preferences. Empty when no topic fits."""

    topic_ids: list[str]


class DraftPosition(_Strict):
    issue_label: str
    topic_ids: list[str]
    claims: list[DraftClaim]


class DraftCandidate(_Strict):
    candidate_id: str  # from the contest record (contests.py); code checks it and fills name and party
    name: str
    party: str | None
    incumbent: bool | None
    website: str | None
    bio: list[DraftClaim]
    positions: list[DraftPosition]
    news: list[str] = Field(description="Source IDs (s1, s2, ...) of fetched news pages about this candidate.")


class DraftCandidateContest(_Strict):
    office: str
    candidates: list[DraftCandidate]


class DraftParty(_Strict):
    name: str
    kind: Literal["issue_committee", "organization", "person", "other"]
    claims: list[DraftMeasureClaim]


class DraftMeasure(_Strict):
    number: str
    title: str
    summary: list[DraftMeasureClaim]
    yes_effect: list[DraftMeasureClaim]
    no_effect: list[DraftMeasureClaim]
    fiscal_impact: list[DraftMeasureClaim]
    supporters: list[DraftParty]
    opponents: list[DraftParty]
    arguments_for: list[DraftMeasureClaim]
    arguments_against: list[DraftMeasureClaim]
    topic_ids: list[str]  # the whole measure; code adds every topic used on its claims
    full_text_url: str | None


class Gap(_Strict):
    about: str
    searched_for: str


class Conflict(_Strict):
    about: str
    claim_ids: list[str]


class DraftOutcome(_Strict):
    result: Literal["passed", "failed", "won", "lost"]
    detail: str
    claims: list[DraftClaim]


class SourceKindLabel(_Strict):
    source_id: str
    kind: SourceKind


class ResearchDraft(_Strict):
    contest_type: Literal["candidate", "measure"]
    candidate: DraftCandidateContest | None
    measure: DraftMeasure | None
    gaps: list[Gap]
    conflicts: list[Conflict]
    outcome: DraftOutcome | None
    source_kinds: list[SourceKindLabel]


# ---------------------------------------------------------------- result (stored and served)


class Citation(DraftCitation):
    verified: bool


class Claim(DraftClaim):
    citations: list[Citation]


class MeasureClaim(DraftMeasureClaim):
    citations: list[Citation]


class Position(DraftPosition):
    claims: list[Claim]


class CandidateResult(DraftCandidate):
    bio: list[Claim]
    positions: list[Position]


class CandidateContest(DraftCandidateContest):
    candidates: list[CandidateResult]


class Party(DraftParty):
    claims: list[MeasureClaim]


class MeasureResult(DraftMeasure):
    summary: list[MeasureClaim]
    yes_effect: list[MeasureClaim]
    no_effect: list[MeasureClaim]
    fiscal_impact: list[MeasureClaim]
    supporters: list[Party]
    opponents: list[Party]
    arguments_for: list[MeasureClaim]
    arguments_against: list[MeasureClaim]


class Outcome(DraftOutcome):
    claims: list[Claim]


class Source(_Strict):
    id: str
    url: str
    title: str
    outlet: str
    domain: str
    kind: SourceKind
    lean: Lean
    lean_provenance: str
    lean_url: str | None
    published_at: str | None
    retrieved_at: str


class Balance(_Strict):
    left: int
    center: int
    right: int
    unrated: int
    balanced: bool
    note: str | None


class ResearchResult(_Strict):
    schema_version: Literal[2]
    contest_id: str
    contest_type: Literal["candidate", "measure"]
    built_at: str
    prompt_version: str
    model: str
    candidate: CandidateContest | None
    measure: MeasureResult | None
    gaps: list[Gap]
    conflicts: list[Conflict]
    balance: Balance
    sources: list[Source]
    outcome: Outcome | None
    # Sources are only from before this date (ISO, exclusive), or null when the research had no cutoff. Added
    # 2026-11-20 without a schema bump: older stored results lack it and are rebuilt (service._current).
    sources_before: str | None = None


# ---------------------------------------------------------------- strict tool schema


def strict_schema(model: type[BaseModel]) -> dict:
    """A model's JSON Schema in the form strict tool use accepts: $refs inlined, titles dropped, and
    additionalProperties false on every object (Pydantic sets it from extra="forbid")."""
    schema = model.model_json_schema()
    defs = schema.pop("$defs", {})

    def inline(node):
        if isinstance(node, dict):
            if "$ref" in node:
                return inline(defs[node["$ref"].rsplit("/", 1)[-1]])
            out = {}
            for key, value in node.items():
                if key == "properties":  # field names, including a field called "title", are kept
                    out[key] = {name: inline(field) for name, field in value.items()}
                elif key != "title":  # Pydantic's display titles are dropped
                    out[key] = inline(value)
            return out
        if isinstance(node, list):
            return [inline(item) for item in node]
        return node

    return inline(schema)
