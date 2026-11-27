"""Comparison output models (Instructions.md, "Output").

Inputs are not redefined here: the profile is app.models.Profile and the research result is
app.research.models.ResearchResult.

Two groups of models:
1. Submission*: what the model writes, through strict structured output. For each answered statement the model
   says whether the contest supports or opposes what the statement says (or both, or not addressed). It never
   sees itself as judging the voter and never writes a stance or the topic alignment. No defaults and no
   length constraints, so the JSON Schema stays inside what strict output accepts. References are checked in
   code (agent.py), where a failure can be sent back to the model once.
2. ComparisonResult: what POST /compare returns. Code builds it: subject identity, topic alignments (derived
   from the per-statement positions and the profile's stances), tallies, unknown lists, resolved claims and sources. No field holds a
   verdict, weight, score or percentage.
"""

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_serializer, model_validator

from app.models import Stance
from app.research.models import Balance, Claim, Conflict, Gap, MeasureClaim, Source

Alignment = Literal["matches", "differs", "mixed", "unclear"]
# What the contest would do about one survey statement as written, independent of any voter's answer.
# "both": parts of the contest point each way. Code combines it with the voter's stance from the profile.
Position = Literal["supports", "opposes", "both", "not_addressed"]
# How the contest relates to one voter's answer. Derived in code from the position and the stance.
Relation = Literal["same", "opposite", "both", "not_addressed"]
SubjectKind = Literal["measure", "candidate"]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class StatementRef(_Strict):
    """A survey statement the explanation relies on, with the exact non-null stance from the profile."""

    statement_id: str
    stance: Stance


# ---------------------------------------------------------------- submission (written by the model)


class SubmittedStatement(_Strict):
    """The model's judgment of the contest against one answered statement as written. It carries no stance: the
    stance comes from the submitted profile, and code derives the relation and the topic alignment."""

    statement_id: str
    position: Position


class SubmittedIssue(_Strict):
    topic_id: str
    statements: list[SubmittedStatement]
    contest_detail: str
    explanation: str
    claim_ids: list[str]


class SubmittedSubject(_Strict):
    subject_key: str  # candidate_id for a candidate, contest_id for a measure
    issues: list[SubmittedIssue]
    alignment_points: list[str]
    difference_points: list[str]
    narrative: str


class Submission(_Strict):
    subjects: list[SubmittedSubject]


# ---------------------------------------------------------------- result (built by code)


class Issue(_Strict):
    topic_id: str
    # null for an answered topic whose importance was not stated (profile importance_unsure). It is still compared.
    tier: int | None = Field(ge=1)
    statements: list[StatementRef] = Field(min_length=1)  # the answers the alignment rests on
    contest_detail: str
    alignment: Alignment  # derived by code from the per-statement relations, never written by the model
    explanation: str
    claim_ids: list[str] = Field(min_length=1)


class UncategorizedEntry(_Strict):
    label: str
    claim_ids: list[str] = Field(min_length=1)


class Tally(_Strict):
    total: int = Field(ge=0)
    compared: int = Field(ge=0)
    matches: int = Field(ge=0)
    differs: int = Field(ge=0)
    mixed: int = Field(ge=0)
    unclear: int = Field(ge=0)
    not_answered: int = Field(ge=0)
    not_in_research: int = Field(ge=0)
    uncategorized: int = Field(ge=0)

    @model_validator(mode="after")
    def _invariants(self) -> "Tally":
        if self.compared != self.matches + self.differs + self.mixed:
            raise ValueError("compared must equal matches + differs + mixed")
        if self.total != self.compared + self.unclear + self.not_answered + self.not_in_research:
            raise ValueError("total must equal compared + unclear + not_answered + not_in_research")
        return self

    @classmethod
    def from_lists(
        cls,
        issues: list[Issue],
        not_answered: list[str],
        not_in_research: list[str],
        uncategorized: list[UncategorizedEntry],
    ) -> "Tally":
        counts = {a: sum(1 for issue in issues if issue.alignment == a) for a in ("matches", "differs", "mixed", "unclear")}
        compared = counts["matches"] + counts["differs"] + counts["mixed"]
        return cls(
            total=compared + counts["unclear"] + len(not_answered) + len(not_in_research),
            compared=compared,
            **counts,
            not_answered=len(not_answered),
            not_in_research=len(not_in_research),
            uncategorized=len(uncategorized),
        )


class Subject(_Strict):
    name: str
    kind: SubjectKind
    candidate_id: str | None = None
    tally: Tally
    issues: list[Issue]
    alignment_points: list[str]
    difference_points: list[str]
    not_answered: list[str]
    not_in_research: list[str]
    uncategorized: list[UncategorizedEntry]
    narrative: str

    @model_validator(mode="after")
    def _consistent(self) -> "Subject":
        if (self.kind == "candidate") != (self.candidate_id is not None):
            raise ValueError("candidate_id is required on candidate subjects and absent on measure subjects")
        if self.tally != Tally.from_lists(self.issues, self.not_answered, self.not_in_research, self.uncategorized):
            raise ValueError("tally does not match the issue and unknown lists")
        placed = [i.topic_id for i in self.issues] + self.not_answered + self.not_in_research
        if len(placed) != len(set(placed)):
            raise ValueError("each relevant topic must land in exactly one place")
        order = [(i.tier is None, i.tier or 0) for i in self.issues]
        if order != sorted(order):
            raise ValueError("issues must be ordered by tier ascending, with importance not stated (null) last")
        return self

    @model_serializer(mode="wrap")
    def _omit_measure_candidate_id(self, handler):  # measure subjects omit candidate_id instead of sending null
        data = handler(self)
        if self.candidate_id is None:
            data.pop("candidate_id", None)
        return data


class ComparisonOk(_Strict):
    status: Literal["ok"]
    contest_id: str
    contest_type: SubjectKind
    profile_hash: str
    research_built_at: str
    subjects: list[Subject] = Field(min_length=1)
    claims: list[MeasureClaim | Claim]
    sources: list[Source]
    gaps: list[Gap]
    conflicts: list[Conflict]
    balance: Balance

    @model_validator(mode="after")
    def _subject_kinds(self) -> "ComparisonOk":
        if any(s.kind != self.contest_type for s in self.subjects):
            raise ValueError("every subject kind must match contest_type")
        if self.contest_type == "measure" and len(self.subjects) != 1:
            raise ValueError("a measure has exactly one subject")
        return self


class ComparisonNeeds(_Strict):
    """needs_research and needs_profile carry only status and contest_id."""

    status: Literal["needs_research", "needs_profile"]
    contest_id: str


ComparisonResult = Annotated[ComparisonOk | ComparisonNeeds, Field(discriminator="status")]
