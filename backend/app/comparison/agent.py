"""Comparison flow (Instructions.md, "Comparison flow").

1. Load the stored research (never build it) and check schema and source cutoff compatibility.
2. In code, index the claims, match them to the voter's topics per subject, and build the not_answered,
   not_in_research and uncategorized lists.
3. One structured model call for the whole contest says, for each answered statement, whether the contest
   supports or opposes what the statement says (or both, or not addressed), and writes the explanations,
   points and narrative. Code checks every reference and sends the errors back once if the answer is invalid.
4. Code combines each position with the voter's stance from the profile (relation_for), derives each topic's
   alignment (derive_alignment), resolves claims and sources, computes the tallies and assembles the result.
No model call is made for a missing profile, missing research, or when no topic can be compared.
"""

import dataclasses
import hashlib
import json
import os
import re
from collections import OrderedDict
from collections.abc import Callable
from typing import Any, Protocol

from pydantic import ValidationError

from app.comparison import data
from app.comparison.data import IndexedClaim, ProfileView, SubjectPlan
from app.comparison.prompts import COMPARISON_PROMPT_VERSION, SYSTEM_PROMPT, build_request, build_retry
from app.comparison.schemas import (
    ComparisonNeeds,
    ComparisonOk,
    Alignment,
    Issue,
    Relation,
    StatementRef,
    Subject,
    SubmittedSubject,
    Submission,
    Tally,
)
from app.models import Profile
from app.research.models import ResearchResult, strict_schema
from app.research.service import ResearchService
from app.research.store import SingleFlight

MODEL = os.environ.get("KYV_COMPARISON_MODEL", "claude-sonnet-5-5")
MAX_TOKENS = 16_000
EFFORT = "medium"
BETAS = ["server-side-fallback-2026-07-01"]
MAX_ATTEMPTS = 2  # the first answer plus one retry with the validation errors
CACHE_SIZE = 256

COMPARISON_UNAVAILABLE = "COMPARISON_UNAVAILABLE"
COMPARISON_FAILED = "COMPARISON_FAILED"
MODEL_REFUSED = "MODEL_REFUSED"

CLOSING = "The final decision is yours."
EM_DASH = "\u2014"
BANNED_PHRASES = (
    "you should vote", "should vote yes", "should vote no", "vote yes on", "vote no on", "i recommend",
    "we recommend", "recommend voting", "leans yes", "leans no", "strong alignment", "best match", "good match",
    "better match", "overall verdict",
)
URL = re.compile(r"https?://|www\.", re.IGNORECASE)
ID_TOKEN = re.compile(r"\b[a-z]{1,3}\d{1,3}\b")  # claim IDs (c4, op10, s5) and statement IDs (s03)
SUBMISSION_SCHEMA = strict_schema(Submission)


class ComparisonError(Exception):
    def __init__(self, code: str, detail: str = ""):
        super().__init__(f"{code}: {detail}" if detail else code)
        self.code = code
        self.detail = detail


# ---------------------------------------------------------------- model client


class ComparisonModel(Protocol):
    async def create(self, **params) -> Any:
        """One Messages API call. Returns the message (content, stop_reason)."""


class AnthropicComparisonModel:
    def __init__(self, client=None):
        self._client = client

    @property
    def configured(self) -> bool:
        return self._client is not None or bool(os.environ.get("ANTHROPIC_API_KEY"))

    async def create(self, **params):
        import anthropic

        if self._client is None:
            self._client = anthropic.AsyncAnthropic()
        try:
            return await self._client.beta.messages.create(**params)
        except anthropic.AuthenticationError as exc:
            raise ComparisonError(COMPARISON_UNAVAILABLE, "Anthropic API key missing or invalid") from exc
        except anthropic.APIStatusError as exc:
            raise ComparisonError(COMPARISON_FAILED, f"HTTP {exc.status_code}") from exc
        except anthropic.APIError as exc:
            raise ComparisonError(COMPARISON_FAILED, type(exc).__name__) from exc


# ---------------------------------------------------------------- cache


class ComparisonCache:
    """In-memory LRU cache. Bounded, never written to disk."""

    def __init__(self, maxsize: int = CACHE_SIZE):
        self.maxsize = maxsize
        self._items: OrderedDict[tuple, ComparisonOk] = OrderedDict()

    def get(self, key: tuple) -> ComparisonOk | None:
        if key not in self._items:
            return None
        self._items.move_to_end(key)
        return self._items[key]

    def put(self, key: tuple, value: ComparisonOk) -> None:
        self._items[key] = value
        self._items.move_to_end(key)
        while len(self._items) > self.maxsize:
            self._items.popitem(last=False)

    def __len__(self) -> int:
        return len(self._items)


def profile_digest(view: ProfileView) -> str:
    """A digest of the profile fields the comparison uses. Part of the cache key next to profile_hash, so a
    client-supplied hash alone can never return a result built from different answers."""
    fields = dataclasses.asdict(view)
    fields["unsure"] = sorted(view.unsure)
    return hashlib.sha256(json.dumps(fields, sort_keys=True).encode()).hexdigest()


# ---------------------------------------------------------------- agent


class ComparisonAgent:
    def __init__(
        self,
        research: ResearchService | Callable[[], ResearchService] | None = None,
        model: ComparisonModel | None = None,
        cache: ComparisonCache | None = None,
        model_name: str = MODEL,
    ):
        self._research = research
        self.model = model or AnthropicComparisonModel()
        self.cache = cache if cache is not None else ComparisonCache()
        self.model_name = model_name
        # Identical requests that arrive together (for example a page rendering twice) share one model call.
        self.flight = SingleFlight()

    def research_service(self) -> ResearchService:
        if self._research is None:
            self._research = ResearchService.default()
        return self._research() if callable(self._research) else self._research

    async def compare(self, profile: Profile | None, contest_id: str) -> ComparisonOk | ComparisonNeeds:
        if profile is None:
            return ComparisonNeeds(status="needs_profile", contest_id=contest_id)
        cutoff = data.configured_cutoff()
        research = await data.load_research(self.research_service(), contest_id, cutoff)
        if research is None:
            return ComparisonNeeds(status="needs_research", contest_id=contest_id)

        view = data.profile_view(profile)
        key = (
            profile.profile_hash, profile_digest(view), contest_id, research.built_at,
            cutoff, COMPARISON_PROMPT_VERSION,
        )
        cached = self.cache.get(key)
        if cached is not None:
            return cached

        async def build() -> ComparisonOk:
            index = data.claim_index(research)
            plans = [data.plan_subject(evidence, view) for evidence in data.subject_evidence(research)]
            submitted = await self._judge(research, plans, view, index) if any(p.expected for p in plans) else {}
            result = assemble(research, plans, view, index, submitted)
            self.cache.put(key, result)
            return result

        return await self.flight.run(json.dumps(key), build)

    def request_params(self, messages: list) -> dict:
        return {
            "model": self.model_name,
            "max_tokens": MAX_TOKENS,
            "system": SYSTEM_PROMPT,
            "messages": messages,
            "output_config": {"effort": EFFORT, "format": {"type": "json_schema", "schema": SUBMISSION_SCHEMA}},
            "betas": BETAS,
            "fallbacks": "default",
        }

    async def _judge(self, research, plans, view, index) -> dict[str, SubmittedSubject]:
        if isinstance(self.model, AnthropicComparisonModel) and not self.model.configured:
            raise ComparisonError(COMPARISON_UNAVAILABLE, "ANTHROPIC_API_KEY is not set")
        messages: list = [{"role": "user", "content": build_request(data.model_input(research, plans, view, index))}]
        errors: list[str] = []
        for _ in range(MAX_ATTEMPTS):
            response = await self.model.create(**self.request_params(messages))
            if response.stop_reason == "refusal":
                raise ComparisonError(MODEL_REFUSED)
            if response.stop_reason == "max_tokens":
                raise ComparisonError(COMPARISON_FAILED, "response hit max_tokens")
            text = "".join(block.text for block in response.content if getattr(block, "type", "") == "text")
            subjects, errors = check_submission(text, plans, view, research)
            if not errors:
                return subjects
            messages.append({"role": "assistant", "content": response.content})
            messages.append({"role": "user", "content": build_retry(errors)})
        raise ComparisonError(COMPARISON_FAILED, "; ".join(errors[:5]))


# ---------------------------------------------------------------- validation


def check_submission(
    text: str, plans: list[SubjectPlan], view: ProfileView, research: ResearchResult
) -> tuple[dict[str, SubmittedSubject], list[str]]:
    """Check every reference in the model's answer. Returns the subjects by key and a list of errors."""
    try:
        submission = Submission.model_validate(json.loads(text))
    except json.JSONDecodeError:
        return {}, ["The answer was not valid JSON."]
    except ValidationError as exc:
        return {}, [f"{'.'.join(map(str, e['loc']))}: {e['msg']}" for e in exc.errors()[:10]]

    errors: list[str] = []
    expected = {plan.evidence.key: plan for plan in plans if plan.expected}
    statements = data.statements_by_id()
    ids = set(data.claim_index(research)) | set(statements)  # never written in text the voter reads
    subjects: dict[str, SubmittedSubject] = {}

    for subject in submission.subjects:
        if subject.subject_key in subjects:
            errors.append(f"Subject {subject.subject_key} appears more than once.")
            continue
        if subject.subject_key not in expected:
            errors.append(f"Unknown subject_key {subject.subject_key}.")
            continue
        subjects[subject.subject_key] = subject
        plan = expected[subject.subject_key]
        seen: set[str] = set()
        for issue in subject.issues:
            where = f"{subject.subject_key}, topic {issue.topic_id}"
            if issue.topic_id in seen:
                errors.append(f"{where}: the topic appears more than once.")
                continue
            seen.add(issue.topic_id)
            if issue.topic_id not in plan.expected:
                errors.append(f"{where}: this topic is not listed for this subject.")
                continue
            allowed = plan.evidence.topics[issue.topic_id]
            errors += _claim_errors(where, issue.claim_ids, allowed, research)
            errors += _statement_errors(where, issue.topic_id, issue.statements, statements, view)
            errors += _text_errors(where, [issue.contest_detail, issue.explanation], ids)
        missing = [t for t in plan.expected if t not in seen]
        if missing:
            errors.append(f"{subject.subject_key}: missing issues for topics {', '.join(missing)}.")
        errors += _text_errors(
            subject.subject_key, [*subject.alignment_points, *subject.difference_points, subject.narrative], ids
        )

    for key in expected:
        if key not in subjects:
            errors.append(f"Missing subject {key}.")
    return subjects, errors


def _claim_errors(where: str, claim_ids: list[str], allowed: list[str], research: ResearchResult) -> list[str]:
    if not claim_ids:
        return [f"{where}: cite at least one claim ID."]
    errors = [f"{where}: claim {c} is not in the claims supplied for this subject and topic." for c in claim_ids if c not in allowed]
    for conflict in research.conflicts:  # a conflict is reported with the claims of both sides
        sides = [c for c in conflict.claim_ids if c in allowed]
        if set(claim_ids) & set(sides) and not set(sides) <= set(claim_ids):
            errors.append(f"{where}: the claims {', '.join(sides)} conflict; cite all of them.")
    return errors


def _statement_errors(where: str, topic_id: str, refs, statements: dict, view: ProfileView) -> list[str]:
    if not refs:
        return [f"{where}: list at least one statement the explanation relies on."]
    errors = []
    answered = view.answers.get(topic_id, {})
    listed = [ref.statement_id for ref in refs]
    for statement_id in sorted({s for s in listed if listed.count(s) > 1}):
        errors.append(f"{where}: statement {statement_id} is listed more than once.")
    missing = [s for s in sorted(answered) if s not in listed]
    if missing:
        errors.append(f"{where}: judge every answered statement of this topic; missing {', '.join(missing)}.")
    for ref in refs:
        statement = statements.get(ref.statement_id)
        if statement is None:
            errors.append(f"{where}: unknown statement {ref.statement_id}.")
        elif statement["topic_id"] != topic_id:
            errors.append(f"{where}: statement {ref.statement_id} belongs to another topic.")
        elif ref.statement_id not in answered:
            errors.append(f"{where}: statement {ref.statement_id} was not answered.")
    return errors


def _text_errors(where: str, texts: list[str], ids: set[str]) -> list[str]:
    errors = []
    for text in texts:
        lowered = text.lower()
        if EM_DASH in text:
            errors.append(f"{where}: remove the em dash character.")
        if URL.search(text):
            errors.append(f"{where}: do not write URLs; cite claim IDs only.")
        leaked = sorted({token for token in ID_TOKEN.findall(text) if token in ids})
        if leaked:
            errors.append(
                f"{where}: remove the IDs {', '.join(leaked)} from the text. Cite claims only in claim_ids and "
                "statements only in statements."
            )
        for phrase in BANNED_PHRASES:
            if phrase in lowered:
                errors.append(f"{where}: remove the phrase \"{phrase}\". Give no recommendation or verdict.")
    return errors


# ---------------------------------------------------------------- assembly


def relation_for(position: str, stance: int) -> Relation | None:
    """How the contest relates to one answer: the model's position on the statement combined with the voter's
    stance from the profile. None for a Neutral (0) answer, which points neither way."""
    if stance == 0:
        return None
    if position in ("both", "not_addressed"):
        return position
    agrees = stance > 0
    return "same" if (position == "supports") == agrees else "opposite"


def relations(issue, view: ProfileView) -> list[tuple[str, int, Relation | None]]:
    """(statement_id, stance from the profile, relation) for each statement the model judged."""
    answered = view.answers[issue.topic_id]
    return [(s.statement_id, answered[s.statement_id], relation_for(s.position, answered[s.statement_id])) for s in issue.statements]


def counted(judged: list[tuple[str, int, Relation | None]]) -> list[tuple[str, int, Relation | None]]:
    """The answers a topic's alignment rests on: addressed by the research, and not Neutral."""
    return [item for item in judged if item[2] not in (None, "not_addressed")]


def derive_alignment(judged: list[tuple[str, int, Relation | None]]) -> Alignment:
    """The topic alignment from the per-answer relations. Answers the research does not address never count."""
    found = {relation for _, _, relation in counted(judged)}
    if not found:
        return "unclear"
    if found == {"same"}:
        return "matches"
    if found == {"opposite"}:
        return "differs"
    return "mixed"


def fixed_narrative(name: str, plan: SubjectPlan) -> str:
    parts = [f"None of your answered topics could be compared with {name}."]
    if plan.not_answered:
        parts.append("The sources cover topics you marked Not sure.")
    if plan.not_in_research:
        parts.append("The sources do not cover some of your top issues.")
    return " ".join([*parts, CLOSING])


def with_closing(narrative: str) -> str:
    narrative = narrative.strip()
    return narrative if "decision is yours" in narrative.lower() else f"{narrative} {CLOSING}".strip()


def assemble(
    research: ResearchResult,
    plans: list[SubjectPlan],
    view: ProfileView,
    index: dict[str, IndexedClaim],
    submitted: dict[str, SubmittedSubject],
) -> ComparisonOk:
    subjects = []
    referenced: set[str] = set()
    for plan in plans:
        evidence, answer = plan.evidence, submitted.get(plan.evidence.key)
        issues = []
        if answer is not None:
            for issue in answer.issues:
                judged = relations(issue, view)
                basis = counted(judged) or judged  # unclear: the answers the explanation starts from
                issues.append(
                    Issue(
                        topic_id=issue.topic_id,
                        tier=view.tiers[issue.topic_id],
                        statements=[StatementRef(statement_id=sid, stance=stance) for sid, stance, _ in basis],
                        contest_detail=issue.contest_detail,
                        alignment=derive_alignment(judged),
                        explanation=issue.explanation,
                        claim_ids=list(dict.fromkeys(issue.claim_ids)),
                    )
                )
            issues.sort(key=lambda issue: data.issue_sort_key(issue.topic_id, view))
        for issue in issues:
            referenced.update(issue.claim_ids)
        for entry in evidence.uncategorized:
            referenced.update(entry.claim_ids)
        subjects.append(
            Subject(
                name=evidence.name,
                kind=evidence.kind,
                candidate_id=evidence.candidate_id,
                tally=Tally.from_lists(issues, plan.not_answered, plan.not_in_research, evidence.uncategorized),
                issues=issues,
                alignment_points=answer.alignment_points if answer else [],
                difference_points=answer.difference_points if answer else [],
                not_answered=plan.not_answered,
                not_in_research=plan.not_in_research,
                uncategorized=evidence.uncategorized,
                narrative=with_closing(answer.narrative) if answer else fixed_narrative(evidence.name, plan),
            )
        )
    for conflict in research.conflicts:
        referenced.update(conflict.claim_ids)

    claims = [indexed.claim for claim_id, indexed in index.items() if claim_id in referenced]
    used_sources = {citation["source_id"] for claim in claims for citation in claim["citations"]}
    return ComparisonOk(
        status="ok",
        contest_id=research.contest_id,
        contest_type=research.contest_type,
        profile_hash=view.profile_hash,
        research_built_at=research.built_at,
        subjects=subjects,
        claims=claims,
        sources=[source for source in research.sources if source.id in used_sources],
        gaps=research.gaps,
        conflicts=research.conflicts,
        balance=research.balance,
    )


# ---------------------------------------------------------------- entry point

_default_agent: ComparisonAgent | None = None


async def compare(profile: Profile | None, contest_id: str) -> ComparisonOk | ComparisonNeeds:
    """Compare a profile with the stored research for one contest, using the default agent."""
    global _default_agent
    if _default_agent is None:
        _default_agent = ComparisonAgent()
    return await _default_agent.compare(profile, contest_id)
