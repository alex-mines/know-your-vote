"""Research access, survey content and evidence preparation for the comparison agent (Instructions.md).

Everything here is deterministic code. The model never sees the raw profile or the raw research result,
only the input built by `model_input`.
"""

import importlib
from collections.abc import Callable
from dataclasses import dataclass, field

from pydantic import ValidationError

from app.comparison.schemas import UncategorizedEntry
from app.content import load_content
from app.models import Profile
from app.research.models import SCHEMA_VERSION, ResearchResult
from app.research.service import NOT_BUILT, ResearchService, ServiceError

# Display labels for the measure sections that can hold uncategorized claims (Instructions.md, research rule 4).
MEASURE_SECTIONS = {
    "summary": "Summary",
    "yes_effect": "What a yes vote does",
    "no_effect": "What a no vote does",
    "fiscal_impact": "Fiscal impact",
    "arguments_for": "Arguments for",
    "arguments_against": "Arguments against",
}
NO_CUTOFF_SUPPORT = object()


# ---------------------------------------------------------------- source cutoff shim


def configured_cutoff():
    """The configured source cutoff as an ISO date string, None when it is off, or NO_CUTOFF_SUPPORT while the
    research agent's cutoff module is not on main yet."""
    try:
        module = importlib.import_module("app.research.cutoff")
    except ModuleNotFoundError:
        return NO_CUTOFF_SUPPORT
    value = module.sources_before()
    return value.isoformat() if value is not None else None


def cutoff_key(cutoff) -> str | None:
    """The cutoff normalized for the cache key: an ISO date, or None when off or unsupported."""
    return None if cutoff is NO_CUTOFF_SUPPORT else cutoff


def research_compatible(result: dict, cutoff) -> bool:
    if result.get("schema_version") != SCHEMA_VERSION:
        return False
    if cutoff is NO_CUTOFF_SUPPORT or cutoff is None:  # unsupported, or off: no source-date restriction
        return True
    return result.get("sources_before") == cutoff


async def load_research(service: ResearchService, contest_id: str, cutoff) -> ResearchResult | None:
    """The stored research, or None when it is missing or incompatible. Never starts a build. Raises
    ServiceError for an unknown contest and for errors other than NOT_BUILT."""
    try:
        stored = await service.get(contest_id, cached_only=True, allow_build=lambda: False)
    except ServiceError as error:
        if error.code == NOT_BUILT:
            return None
        raise
    if not isinstance(stored, dict) or not research_compatible(stored, cutoff):
        return None
    if "sources_before" not in ResearchResult.model_fields:  # until the cutoff change adds the field
        stored = {key: value for key, value in stored.items() if key != "sources_before"}
    try:
        return ResearchResult.model_validate(stored)
    except ValidationError:
        return None


# ---------------------------------------------------------------- survey content


def topic_order() -> list[str]:
    return [topic["id"] for topic in load_content()["topics"]]


def topic_names() -> dict[str, str]:
    return {topic["id"]: topic["name"] for topic in load_content()["topics"]}


def statements_by_id() -> dict[str, dict]:
    return {statement["id"]: statement for statement in load_content()["statements"]}


# ---------------------------------------------------------------- profile


@dataclass
class ProfileView:
    """What the comparison uses from the profile. Never holds location, context or updated_at."""

    profile_hash: str
    tiers: dict[str, int | None]  # answered topics only
    answers: dict[str, dict[str, int]]  # topic_id -> statement_id -> non-null stance
    unsure: set[str]
    top_issues: list[str]
    not_sure: list[str]
    importance_unsure: list[str]
    axes: dict[str, str]

    def answered(self, topic_id: str) -> bool:
        return topic_id in self.tiers


def profile_view(profile: Profile) -> ProfileView:
    statements = statements_by_id()
    answers: dict[str, dict[str, int]] = {}
    for answer in profile.answers:
        statement = statements.get(answer.statement_id)
        if statement is not None and answer.stance is not None:
            answers.setdefault(statement["topic_id"], {})[answer.statement_id] = answer.stance
    tiers: dict[str, int | None] = {}
    unsure: set[str] = set()
    for topic in profile.topics:
        if topic.unsure or not answers.get(topic.topic_id):
            unsure.add(topic.topic_id)
        else:
            tiers[topic.topic_id] = topic.tier  # null tier: importance not stated, still compared
    unsure |= {topic_id for topic_id in topic_order() if topic_id not in tiers}
    return ProfileView(
        profile_hash=profile.profile_hash,
        tiers=tiers,
        answers={topic_id: answers[topic_id] for topic_id in tiers},
        unsure=unsure,
        top_issues=[topic_id for topic_id in profile.top_issues if topic_id in tiers],
        not_sure=list(profile.not_sure),
        importance_unsure=list(profile.importance_unsure),
        axes={"fiscal": profile.axes.fiscal.label, "social": profile.axes.social.label},
    )


def issue_sort_key(topic_id: str, view: ProfileView) -> tuple:
    """Tier ascending, importance not stated (null) last, ties in survey topic order."""
    tier = view.tiers.get(topic_id)
    return (tier is None, tier or 0, topic_order().index(topic_id))


# ---------------------------------------------------------------- research evidence


@dataclass
class IndexedClaim:
    claim: dict  # the claim exactly as stored, with its citations
    where: str  # where it sits in the research, for the model input


def claim_index(research: ResearchResult) -> dict[str, IndexedClaim]:
    """Every claim by ID across the nested sections. Outcome claims are left out of the evidence."""
    index: dict[str, IndexedClaim] = {}
    if research.measure is not None:
        measure = research.measure
        for section, label in MEASURE_SECTIONS.items():
            for claim in getattr(measure, section):
                index[claim.id] = IndexedClaim(claim.model_dump(), label)
        for side, parties in (("Supporter", measure.supporters), ("Opponent", measure.opponents)):
            for party in parties:
                for claim in party.claims:
                    index[claim.id] = IndexedClaim(claim.model_dump(), f"{side}: {party.name}")
    if research.candidate is not None:
        for candidate in research.candidate.candidates:
            for claim in candidate.bio:
                index[claim.id] = IndexedClaim(claim.model_dump(), f"{candidate.name}: background")
            for position in candidate.positions:
                for claim in position.claims:
                    index[claim.id] = IndexedClaim(claim.model_dump(), f"{candidate.name}: {position.issue_label}")
    return index


@dataclass
class SubjectEvidence:
    key: str  # candidate_id for a candidate, contest_id for a measure
    name: str
    kind: str
    candidate_id: str | None
    topics: dict[str, list[str]] = field(default_factory=dict)  # topic_id -> claim IDs, research order
    uncategorized: list[UncategorizedEntry] = field(default_factory=list)

    def add(self, topic_ids: list[str], claim_ids: list[str]) -> None:
        valid = set(topic_order())
        for topic_id in topic_ids:
            if topic_id in valid:
                bucket = self.topics.setdefault(topic_id, [])
                bucket.extend(claim_id for claim_id in claim_ids if claim_id not in bucket)


def measure_name(number: str, title: str) -> str:
    return title if not number or number in title else f"{number}: {title}"


def subject_evidence(research: ResearchResult) -> list[SubjectEvidence]:
    """One entry per subject, in research order, with the claims matched to each survey topic."""
    if research.measure is not None:
        measure = research.measure
        subject = SubjectEvidence(research.contest_id, measure_name(measure.number, measure.title), "measure", None)
        for section, label in MEASURE_SECTIONS.items():
            for claim in getattr(measure, section):
                if claim.topic_ids:
                    subject.add(claim.topic_ids, [claim.id])
                else:
                    subject.uncategorized.append(UncategorizedEntry(label=label, claim_ids=[claim.id]))
        for party in [*measure.supporters, *measure.opponents]:
            for claim in party.claims:  # tagged supporter and opponent claims count; untagged ones are left out
                subject.add(claim.topic_ids, [claim.id])
        return [subject]
    subjects = []
    for candidate in research.candidate.candidates if research.candidate is not None else []:
        subject = SubjectEvidence(candidate.candidate_id, candidate.name, "candidate", candidate.candidate_id)
        for position in candidate.positions:
            claim_ids = [claim.id for claim in position.claims]
            if not claim_ids:
                continue
            if position.topic_ids:
                subject.add(position.topic_ids, claim_ids)
            else:
                subject.uncategorized.append(UncategorizedEntry(label=position.issue_label, claim_ids=claim_ids))
        subjects.append(subject)
    return subjects


# ---------------------------------------------------------------- per-subject plan


@dataclass
class SubjectPlan:
    evidence: SubjectEvidence
    expected: list[str]  # topics the model must judge, in issue order
    not_answered: list[str]
    not_in_research: list[str]


def plan_subject(evidence: SubjectEvidence, view: ProfileView) -> SubjectPlan:
    """Place every relevant topic in exactly one list: issues, not_answered or not_in_research."""
    order = topic_order()
    covered = set(evidence.topics)
    expected = sorted((t for t in covered if view.answered(t)), key=lambda t: issue_sort_key(t, view))
    not_answered = [t for t in order if t in covered and not view.answered(t)]
    not_in_research = [t for t in order if t in view.top_issues and t not in covered]
    return SubjectPlan(evidence, expected, not_answered, not_in_research)


# ---------------------------------------------------------------- model input


def model_input(research: ResearchResult, plans: list[SubjectPlan], view: ProfileView, index: dict[str, IndexedClaim]) -> dict:
    """The one input for the whole contest. Only subjects with topics to judge are included."""
    names = topic_names()
    statements = statements_by_id()
    sources = {source.id: source for source in research.sources}
    stance_words = {-2: "strongly disagree", -1: "disagree", 0: "neutral", 1: "agree", 2: "strongly agree"}
    judged = sorted({t for plan in plans for t in plan.expected}, key=lambda t: issue_sort_key(t, view))

    def claim_entry(claim_id: str) -> dict:
        indexed = index[claim_id]
        return {
            "claim_id": claim_id,
            "where": indexed.where,
            "text": indexed.claim["text"],
            "quotes": [
                {
                    "quote": citation["quote"],
                    "source": sources[citation["source_id"]].title if citation["source_id"] in sources else "",
                    "outlet": sources[citation["source_id"]].outlet if citation["source_id"] in sources else "",
                    "lean": sources[citation["source_id"]].lean if citation["source_id"] in sources else "unrated",
                }
                for citation in indexed.claim["citations"]
            ],
        }

    subjects = []
    evidence_ids: set[str] = set()
    for plan in plans:
        if not plan.expected:
            continue
        topics = []
        for topic_id in plan.expected:
            claim_ids = plan.evidence.topics[topic_id]
            evidence_ids.update(claim_ids)
            topics.append({"topic_id": topic_id, "claims": [claim_entry(c) for c in claim_ids]})
        subjects.append({"subject_key": plan.evidence.key, "name": plan.evidence.name, "kind": plan.evidence.kind, "topics": topics})

    return {
        "contest": {"contest_id": research.contest_id, "contest_type": research.contest_type},
        "voter": {
            "axes": view.axes,
            "top_issues": view.top_issues,
            "not_sure_topics": view.not_sure,
            "topics": [
                {
                    "topic_id": topic_id,
                    "name": names[topic_id],
                    "tier": view.tiers[topic_id],
                    "importance": "not stated" if view.tiers[topic_id] is None else f"tier {view.tiers[topic_id]}",
                    "statements": [
                        {
                            "statement_id": statement_id,
                            "text": statements[statement_id]["text"],
                            "meaning_note": statements[statement_id]["meaning_note"],
                            "stance": stance,
                            "answer": stance_words[stance],
                        }
                        for statement_id, stance in sorted(view.answers[topic_id].items())
                    ],
                }
                for topic_id in judged
            ],
        },
        "subjects": subjects,
        "conflicts": [
            {"about": c.about, "claim_ids": c.claim_ids, "claims": {i: index[i].claim["text"] for i in c.claim_ids if i in index}}
            for c in research.conflicts
            if evidence_ids.intersection(c.claim_ids)
        ],
        "gaps": [{"about": g.about, "searched_for": g.searched_for} for g in research.gaps],
    }


ResearchProvider = Callable[[], ResearchService]
