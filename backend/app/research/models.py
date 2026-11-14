"""ResearchResult and ResearchDraft (RESEARCH_SPEC.md section 5).

ResearchDraft is what the model writes, through the strict `submit_result` tool. ResearchResult is what the
backend stores and serves: the draft after verification, plus the fields only code sets (verified flags,
sources with leans, balance, build metadata).

The draft classes have no defaults and no length or count constraints, so their JSON Schema stays inside
what strict tool use accepts. Lengths and counts are enforced in code (verify.py), where a failure can be
reported back to the model instead of rejected by the grammar.
"""

from typing import Literal

from pydantic import BaseModel, ConfigDict

SCHEMA_VERSION = 1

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


class DraftPosition(_Strict):
    issue_label: str
    topic_ids: list[str]
    claims: list[DraftClaim]


class DraftCandidate(_Strict):
    name: str
    party: str | None
    incumbent: bool | None
    website: str | None
    bio: list[DraftClaim]
    positions: list[DraftPosition]
    news: list[str]


class DraftCandidateContest(_Strict):
    office: str
    candidates: list[DraftCandidate]


class DraftParty(_Strict):
    name: str
    kind: Literal["issue_committee", "organization", "person", "other"]
    claims: list[DraftClaim]


class DraftMeasure(_Strict):
    number: str
    title: str
    summary: list[DraftClaim]
    yes_effect: list[DraftClaim]
    no_effect: list[DraftClaim]
    fiscal_impact: list[DraftClaim]
    supporters: list[DraftParty]
    opponents: list[DraftParty]
    arguments_for: list[DraftClaim]
    arguments_against: list[DraftClaim]
    topic_ids: list[str]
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


class Position(DraftPosition):
    claims: list[Claim]


class CandidateResult(DraftCandidate):
    bio: list[Claim]
    positions: list[Position]


class CandidateContest(DraftCandidateContest):
    candidates: list[CandidateResult]


class Party(DraftParty):
    claims: list[Claim]


class MeasureResult(DraftMeasure):
    summary: list[Claim]
    yes_effect: list[Claim]
    no_effect: list[Claim]
    fiscal_impact: list[Claim]
    supporters: list[Party]
    opponents: list[Party]
    arguments_for: list[Claim]
    arguments_against: list[Claim]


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
    schema_version: Literal[1]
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
