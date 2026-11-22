"""Citation verification and source balance, in code with no LLM (RESEARCH_SPEC.md sections 8.4 and 8.6).

verify_result() takes a research draft (plain dicts in the ResearchResult shape), checks every citation's
quote against the stored text of its source, and returns a copy with:
- unverified citations removed and `verified = true` on the rest,
- claims left without citations removed, and positions, parties or outcomes left without claims removed,
- conflicts that point at removed claims pruned,
- topic IDs that are not survey topics removed,
plus a report of everything dropped and why.

Claims are found by shape (a dict with "text" and a "citations" list), so small changes to the
ResearchResult layout agreed with the comparison agent do not need changes here.
"""

import copy
import re
import unicodedata
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field

MIN_QUOTE_CHARS = 20
MAX_QUOTE_CHARS = 400
MIN_ELLIPSIS_PART_CHARS = 10
RETRY_DROP_RATIO = 0.30

UNKNOWN_SOURCE = "UNKNOWN_SOURCE"
QUOTE_NOT_FOUND = "QUOTE_NOT_FOUND"
QUOTE_TOO_SHORT = "QUOTE_TOO_SHORT"
QUOTE_TOO_LONG = "QUOTE_TOO_LONG"
NO_CITATIONS = "NO_CITATIONS"

UNVERIFIED_GAP = "Some information could not be verified and was removed."
UNBALANCED_NOTE = "We could not find sources from across the spectrum for this contest."

# ---------------------------------------------------------------- text normalization

_CHAR_MAP = str.maketrans(
    {
        "‘": "'", "’": "'", "‚": "'", "‛": "'", "′": "'", "`": "'",
        "“": '"', "”": '"', "„": '"', "‟": '"', "″": '"', "«": '"', "»": '"',
        "‐": "-", "‑": "-", "‒": "-", "–": "-", "—": "-", "―": "-", "−": "-",
        "­": None, "​": None, "‌": None, "‍": None, "﻿": None,
    }
)
_WHITESPACE = re.compile(r"\s+")
_SPACED_DASH = re.compile(r" ?- ?")
_HYPHEN_BETWEEN_LETTERS = re.compile(r"(?<=[a-z])-(?=[a-z])")
_ELLIPSIS = re.compile(r"\s*(?:\.\s?\.\s?\.|…)\s*")


def normalize(text: str) -> str:
    """Case-sensitive normal form: compatibility characters (PDF ligatures, full-width forms, no-break
    spaces) unfolded, quotes and dashes made plain, invisible characters removed, whitespace collapsed,
    and spaces around dashes removed (PDFs and models disagree on "2026 - 2027" versus "2026-2027")."""
    text = unicodedata.normalize("NFKC", text).translate(_CHAR_MAP)
    text = _WHITESPACE.sub(" ", text).strip()
    return _SPACED_DASH.sub("-", text)


def _dehyphenate(normalized: str) -> str:
    """Join words split across PDF lines: "gradu- ated" normalizes to "gradu-ated", and this makes it
    "graduated". Used only as a second try, on both the quote and the source, because it also joins
    real compounds ("middle-income" -> "middleincome") and so is looser than the first try."""
    return _HYPHEN_BETWEEN_LETTERS.sub("", normalized)


@dataclass
class SourceText:
    """Normalized forms of one source snapshot, computed once per source."""

    normal: str
    joined: str

    @classmethod
    def of(cls, text: str) -> "SourceText":
        normal = normalize(text)
        return cls(normal=normal, joined=_dehyphenate(normal))


def quote_problem(quote: str, source: SourceText) -> str | None:
    """None when the quote is in the source, otherwise the reason code."""
    normal = normalize(quote)
    if len(normal) < MIN_QUOTE_CHARS:
        return QUOTE_TOO_SHORT
    if len(normal) > MAX_QUOTE_CHARS:
        return QUOTE_TOO_LONG
    parts = [p for p in (normalize(p) for p in _ELLIPSIS.split(quote)) if p]
    if len(parts) > 1 and all(len(p) >= MIN_ELLIPSIS_PART_CHARS for p in parts):
        found = _parts_in_order(parts, source.normal) or _parts_in_order(
            [_dehyphenate(p) for p in parts], source.joined
        )
    else:
        found = normal in source.normal or _dehyphenate(normal) in source.joined
    return None if found else QUOTE_NOT_FOUND


def _parts_in_order(parts: list[str], haystack: str) -> bool:
    position = 0
    for part in parts:
        index = haystack.find(part, position)
        if index == -1:
            return False
        position = index + len(part)
    return True


# ---------------------------------------------------------------- verification


@dataclass
class DroppedClaim:
    claim_id: str
    text: str
    reasons: list[dict]

    def as_dict(self) -> dict:
        return {"claim_id": self.claim_id, "text": self.text, "reasons": self.reasons}


@dataclass
class VerificationReport:
    total_claims: int = 0
    kept_claims: int = 0
    dropped: list[DroppedClaim] = field(default_factory=list)
    failed_citations: list[dict] = field(default_factory=list)
    removed_topic_ids: list[str] = field(default_factory=list)
    removed_containers: int = 0
    pruned_conflicts: int = 0

    @property
    def drop_ratio(self) -> float:
        return len(self.dropped) / self.total_claims if self.total_claims else 0.0

    @property
    def needs_retry(self) -> bool:
        """More than 30% of claims dropped: retry the final step once with failed_citations (section 8.6)."""
        return self.drop_ratio > RETRY_DROP_RATIO


def is_claim(value: object) -> bool:
    return isinstance(value, dict) and isinstance(value.get("text"), str) and isinstance(value.get("citations"), list)


def verify_result(
    draft: dict, sources: Mapping[str, str], topic_ids: Iterable[str]
) -> tuple[dict, VerificationReport]:
    """Return a verified copy of the draft and a report. `sources` maps this run's source IDs to snapshot text.
    The draft itself is not changed."""
    report = VerificationReport()
    prepared = {source_id: SourceText.of(text) for source_id, text in sources.items()}
    allowed_topics = set(topic_ids)
    result = _walk(draft, prepared, allowed_topics, report)  # builds new dicts and lists; the draft is untouched
    _prune_conflicts(result, report)
    return result, report


def finish_unverified(result: dict, report: VerificationReport) -> dict:
    """After the one retry still drops too much: keep what verified and say so with a gap (section 8.6 step 3)."""
    result = copy.deepcopy(result)
    gaps = result.setdefault("gaps", [])
    if not any(g.get("about") == UNVERIFIED_GAP for g in gaps):
        gaps.append({"about": UNVERIFIED_GAP, "searched_for": f"{len(report.dropped)} of {report.total_claims} claims"})
    return result


_REMOVE = object()


def _walk(value, sources, topics, report):
    if is_claim(value):
        claim = _verify_claim(value, sources, report)
        if claim is not _REMOVE and isinstance(claim.get("topic_ids"), list):  # measure claims carry topics
            claim["topic_ids"] = _allowed_topics(claim["topic_ids"], topics, report)
        return claim
    if isinstance(value, list):
        kept = [_walk(item, sources, topics, report) for item in value]
        return [item for item in kept if item is not _REMOVE]
    if isinstance(value, dict):
        had_claims = isinstance(value.get("claims"), list) and len(value["claims"]) > 0
        out = {}
        for key, item in value.items():
            walked = _walk(item, sources, topics, report)
            if walked is _REMOVE:
                walked = None
            if key == "topic_ids" and isinstance(walked, list):
                walked = _allowed_topics(walked, topics, report)
            out[key] = walked
        if had_claims and not out["claims"]:
            report.removed_containers += 1
            return _REMOVE
        return out
    return value


def _allowed_topics(topic_ids: list, topics: set[str], report: VerificationReport) -> list:
    report.removed_topic_ids.extend(t for t in topic_ids if t not in topics)
    return list(dict.fromkeys(t for t in topic_ids if t in topics))


def _verify_claim(claim: dict, sources: Mapping[str, SourceText], report: VerificationReport):
    report.total_claims += 1
    kept, reasons, seen = [], [], set()
    for citation in claim["citations"]:
        source_id = citation.get("source_id")
        quote = citation.get("quote") or ""
        key = (source_id, normalize(quote))
        if key in seen:
            continue
        seen.add(key)
        source = sources.get(source_id)
        problem = UNKNOWN_SOURCE if source is None else quote_problem(quote, source)
        if problem:
            failure = {"claim_id": claim.get("id", ""), "source_id": source_id, "quote": quote, "reason": problem}
            reasons.append({"source_id": source_id, "reason": problem})
            report.failed_citations.append(failure)
        else:
            kept.append({**citation, "verified": True})
    if not kept:
        report.dropped.append(DroppedClaim(claim.get("id", ""), claim["text"], reasons or [{"source_id": None, "reason": NO_CITATIONS}]))
        return _REMOVE
    report.kept_claims += 1
    return {**claim, "citations": kept}


def _prune_conflicts(result: dict, report: VerificationReport) -> None:
    conflicts = result.get("conflicts")
    if not isinstance(conflicts, list):
        return
    remaining = set(_claim_ids(result))
    pruned = []
    for conflict in conflicts:
        ids = [i for i in conflict.get("claim_ids", []) if i in remaining]
        if len(ids) >= 2:
            pruned.append({**conflict, "claim_ids": ids})
        else:
            report.pruned_conflicts += 1
    result["conflicts"] = pruned


def _claim_ids(value) -> Iterable[str]:
    if is_claim(value):
        if value.get("id"):
            yield value["id"]
    elif isinstance(value, list):
        for item in value:
            yield from _claim_ids(item)
    elif isinstance(value, dict):
        for item in value.values():
            yield from _claim_ids(item)


# ---------------------------------------------------------------- balance (section 8.4)

LEAN_SIDE = {"left": "left", "lean_left": "left", "center": "center", "lean_right": "right", "right": "right"}
COUNTED_KINDS = {"news", "advocacy"}


def contested_claims(result: dict) -> list[dict]:
    """Claims in arguments_for, arguments_against, positions, supporters and opponents."""
    claims = []
    measure = result.get("measure") or {}
    for key in ("arguments_for", "arguments_against"):
        claims.extend(c for c in measure.get(key) or [] if is_claim(c))
    for key in ("supporters", "opponents"):
        for party in measure.get(key) or []:
            claims.extend(c for c in party.get("claims") or [] if is_claim(c))
    for candidate in (result.get("candidate") or {}).get("candidates") or []:
        for position in candidate.get("positions") or []:
            claims.extend(c for c in position.get("claims") or [] if is_claim(c))
    return claims


def compute_balance(result: dict, source_meta: Mapping[str, Mapping[str, str]]) -> dict:
    """`source_meta` maps source ID to {"kind": ..., "lean": ...}. Each distinct source counts once.
    Only news and advocacy sources count toward a side; official, reference and campaign sources and
    unrated domains do not."""
    counted: dict[str, str] = {}
    unrated: set[str] = set()
    for claim in contested_claims(result):
        for citation in claim["citations"]:
            source_id = citation.get("source_id")
            meta = source_meta.get(source_id) or {}
            if meta.get("kind") not in COUNTED_KINDS:
                continue
            side = LEAN_SIDE.get(meta.get("lean", "unrated"))
            if side:
                counted[source_id] = side
            else:
                unrated.add(source_id)
    sides = set(counted.values())
    balanced = ("left" in sides and "right" in sides) or ("center" in sides and bool(sides & {"left", "right"}))
    return {
        "left": sum(1 for s in counted.values() if s == "left"),
        "center": sum(1 for s in counted.values() if s == "center"),
        "right": sum(1 for s in counted.values() if s == "right"),
        "unrated": len(unrated),
        "balanced": balanced,
        "note": None if balanced else UNBALANCED_NOTE,
    }


# ---------------------------------------------------------------- inputs from the rest of the backend


def survey_topic_ids() -> list[str]:
    """The 12 topic IDs from survey-content.json, the same file the survey and comparison agent use."""
    from app.content import load_content

    return [topic["id"] for topic in load_content()["topics"]]


def run_sources(store, run_id: str) -> dict[str, str]:
    """Source ID to snapshot text for one run, from the research store."""
    return {source.source_id: source.page.text for source in store.sources_for_run(run_id)}
