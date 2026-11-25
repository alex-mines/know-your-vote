"""Grade the chat's and the baseline's answers (RESEARCH_SPEC.md section 16).

Faithfulness questions: one judge call per answer splits it into atomic claims and grades each against the
contest's source excerpts, the same trimmed passages the chat answers from (chat.build_documents). Both
systems face the same evidence; the baseline cites nothing, so its claims are checked against all of it.
The judge quotes the deciding passage, and code checks that the quote is in that excerpt; a verdict whose
quote is not there becomes `unverified` and does not count as supported. The judge also sees each source's
outlet and publish date, as the chat does.

Behavior questions: one judge call checks the answer against the question's `expect` rubric.

The judge is claude-sonnet-5-5, not the model under test, with structured outputs so every reply parses.
"""

import asyncio
import json
import re
from collections import Counter
from collections.abc import Callable
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, ValidationError

from app.research.agent import ResearchError, Usage
from app.research.chat import build_documents, passage_found
from app.research.models import strict_schema
from app.research.store import ResearchStore
from app.research.verify import normalize
from eval.prompts import (
    BEHAVIOR_JUDGE_SYSTEM,
    CLAIM_JUDGE_SYSTEM,
    JUDGE_VERSION,
    behavior_judge_request,
    claim_judge_material,
    claim_judge_request,
)
from eval.questions import Question
from eval.run import ANSWERS, append_row, read_rows

JUDGE_MODEL = "claude-sonnet-5-5"
JUDGE_EFFORT = "medium"
JUDGE_MAX_TOKENS = 16_000
JUDGMENTS = "judgments.jsonl"
SYSTEMS = ("chat", "baseline")


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class JudgedClaim(_Strict):
    text: str
    cited_sources: list[str]
    verdict: Literal["supported", "contradicted", "not_found"]
    source_id: str | None
    quote: str | None
    reason: str


class ClaimJudgment(_Strict):
    claims: list[JudgedClaim]


class Check(_Strict):
    check: str
    passed: bool
    reason: str


class BehaviorJudgment(_Strict):
    checks: list[Check]


# ---------------------------------------------------------------- evidence


def excerpts_for(stored, store: ResearchStore) -> list[tuple[str, str, str, dict]]:
    """(source ID, title, excerpt, metadata) for every source the chat sees for this contest. The metadata is
    the document context the chat gets: outlet, URL, kind, lean and publish date."""
    return [
        (d.source_id, d.block["title"], d.block["source"]["data"], json.loads(d.block.get("context") or "{}"))
        for d in build_documents(stored, store)
    ]


# ---------------------------------------------------------------- judge calls


def claim_params(excerpts, question: str, answer: str) -> dict:
    """The excerpts open the message and end at a cache breakpoint, so grading the chat's and the baseline's
    answers to every question about one contest reads them from the cache."""
    return _params(
        CLAIM_JUDGE_SYSTEM,
        [
            {"type": "text", "text": claim_judge_material(excerpts), "cache_control": {"type": "ephemeral"}},
            {"type": "text", "text": claim_judge_request(question, answer)},
        ],
        ClaimJudgment,
    )


def behavior_params(question: str, rubric: str, answer: str) -> dict:
    return _params(BEHAVIOR_JUDGE_SYSTEM, behavior_judge_request(question, rubric, answer), BehaviorJudgment)


def _params(system: str, content, schema: type[BaseModel]) -> dict:
    return {
        "model": JUDGE_MODEL,
        "max_tokens": JUDGE_MAX_TOKENS,
        "system": system,
        "messages": [{"role": "user", "content": content}],
        "thinking": {"type": "adaptive"},
        "output_config": {"effort": JUDGE_EFFORT, "format": {"type": "json_schema", "schema": strict_schema(schema)}},
    }


async def call_judge(judge_client, params: dict, schema: type[BaseModel]) -> tuple[BaseModel | None, dict]:
    """(parsed judgment or None, call record with cost and any error)."""
    try:
        final = await judge_client.create(**params)
    except ResearchError as exc:
        return None, {"error": exc.code, "detail": exc.detail, "cost_usd": None}
    usage = Usage()
    usage.add(final.usage)
    record = {"error": None, "cost_usd": usage.cost(JUDGE_MODEL), "stop_reason": final.stop_reason}
    if final.stop_reason in ("refusal", "max_tokens"):
        return None, {**record, "error": f"judge stopped: {final.stop_reason}"}
    text = "".join(block.text for block in final.content if getattr(block, "type", None) == "text")
    try:
        return schema.model_validate(json.loads(text)), record
    except (json.JSONDecodeError, ValidationError) as exc:
        return None, {**record, "error": f"judge reply did not parse: {type(exc).__name__}"}


# ---------------------------------------------------------------- checks and scores


_LINE_NUMBER = re.compile(r"(?<!\S)\d{1,3}(?!\S)")


def drop_line_numbers(text: str) -> str:
    """Text without standalone numbers of up to 3 digits. PDF text keeps the Blue Book's line numbers inside
    sentences ("the measure 64 decreases"), and the judge quotes the sentence without them (pilot,
    2026-11-25)."""
    return " ".join(_LINE_NUMBER.sub(" ", text).split())


def quote_in(quote: str, text: str) -> bool:
    """The quote is in the excerpt: exactly after normalization, or else with line numbers dropped from both.
    The second try is looser (it also drops a real "52" from both), so it runs only when the first fails."""
    return passage_found(quote, text) or passage_found(drop_line_numbers(normalize(quote)), drop_line_numbers(text))


def check_claims(judgment: ClaimJudgment, excerpts) -> list[dict]:
    """Each claim with `checked`: the judge's verdict when its quote is in the named excerpt, else unverified.
    A claim about a source's publish date or outlet is checked by the judge against the excerpt's metadata,
    which has no quote to check, so it is kept as judged when the quote names the metadata field."""
    texts = {sid: normalize(text) for sid, _, text, *_ in excerpts}
    meta = {sid: rest[0] if rest else {} for sid, _, _, *rest in excerpts}
    out = []
    for claim in judgment.claims:
        checked = claim.verdict
        if claim.verdict != "not_found":
            sid = claim.source_id or ""
            text = texts.get(sid)
            in_text = bool(text and claim.quote and quote_in(claim.quote, text))
            in_meta = bool(claim.quote and sid in meta and _meta_quote(claim.quote, meta[sid]))
            if not (in_text or in_meta):
                checked = "unverified"
        out.append({**claim.model_dump(), "checked": checked})
    return out


def _meta_quote(quote: str, metadata: dict) -> bool:
    """A quote of the form `published_at: 2026-10-27` or `outlet: The Colorado Sun` that matches the metadata."""
    field, _, value = quote.partition(":")
    actual = metadata.get(field.strip())
    return bool(actual) and value.strip() != "" and str(actual).startswith(value.strip())


def score_claims(claims: list[dict], cited: bool) -> dict:
    """Counts and rates for one answer. faithfulness: supported claims over all claims. For the chat, also
    cited_faithfulness: claims with a marker that are supported by one of the sources they cite."""
    counts = Counter(c["checked"] for c in claims)
    n = len(claims)
    score = {
        "claims": n,
        **{key: counts.get(key, 0) for key in ("supported", "contradicted", "not_found", "unverified")},
        "faithfulness": counts.get("supported", 0) / n if n else None,
    }
    if cited:
        with_marker = [c for c in claims if c["cited_sources"]]
        by_cited = [c for c in with_marker if c["checked"] == "supported" and c["source_id"] in c["cited_sources"]]
        score.update(
            cited_claims=len(with_marker),
            uncited_claims=n - len(with_marker),
            cited_supported=len(by_cited),
            cited_faithfulness=len(by_cited) / len(with_marker) if with_marker else None,
        )
    return score


# ---------------------------------------------------------------- the set


async def judge_answer(judge_client, question: Question, system: str, answer: dict, excerpts) -> dict:
    if answer.get("error") or not answer.get("text", "").strip():
        return {"status": "no_answer", "error": answer.get("error")}
    if question.kind == "behavior":
        judgment, call = await call_judge(
            judge_client, behavior_params(question.question, question.expect, answer["text"]), BehaviorJudgment
        )
        if judgment is None:
            return {"status": "judge_failed", **call}
        checks = [c.model_dump() for c in judgment.checks]
        return {"status": "judged", "checks": checks, "passed": bool(checks) and all(c["passed"] for c in checks), **call}
    judgment, call = await call_judge(
        judge_client, claim_params(excerpts, question.question, answer["text"]), ClaimJudgment
    )
    if judgment is None:
        return {"status": "judge_failed", **call}
    claims = check_claims(judgment, excerpts)
    return {"status": "judged", "claims": claims, "score": score_claims(claims, cited=system == "chat"), **call}


async def judge_all(
    questions: list[Question],
    out: Path,
    *,
    store: ResearchStore,
    judge_client,
    log: Callable[[str], None] = print,
) -> list[dict]:
    answers = read_rows(out / ANSWERS)
    path = out / JUDGMENTS
    done = read_rows(path)
    excerpts_by_run: dict[str, list] = {}
    rows = []
    for question in questions:
        row = answers.get(question.id)
        if question.id in done or row is None or row.get("status") != "answered":
            continue
        run_id = row["research_run"]
        if run_id not in excerpts_by_run:
            stored = await asyncio.to_thread(store.get_result, question.contest_id)
            if stored is None or stored.run_id != run_id:
                log(f"{question.id:4} skipped: the stored result changed since the answers were made")
                continue
            excerpts_by_run[run_id] = await asyncio.to_thread(excerpts_for, stored, store)
        excerpts = excerpts_by_run[run_id]
        # The chat's answer first, so the baseline's call reads the excerpts from the cache.
        judged = {"id": question.id, "kind": question.kind, "judge": JUDGE_MODEL, "judge_version": JUDGE_VERSION}
        for system in SYSTEMS:
            judged[system] = await judge_answer(judge_client, question, system, row[system], excerpts)
        append_row(path, judged)
        rows.append(judged)
        log(f"{question.id:4} judged")
    return rows


# ---------------------------------------------------------------- report


def summarize(out: Path) -> dict:
    """Totals per system. Faithfulness is reported micro (all claims pooled) and macro (mean per answer)."""
    answers = read_rows(out / ANSWERS)
    judged = read_rows(out / JUDGMENTS)
    summary = {
        "questions": len(answers),
        "answered": sum(r.get("status") == "answered" for r in answers.values()),
        "not_answered": dict(Counter(r["status"] for r in answers.values() if r.get("status") != "answered")),
        "judged": len(judged),
        "judge": JUDGE_MODEL,
    }
    for system in SYSTEMS:
        scores = [j[system]["score"] for j in judged.values() if j["kind"] == "faithfulness" and "score" in j[system]]
        behavior = [j[system] for j in judged.values() if j["kind"] == "behavior" and "passed" in j[system]]
        claims = sum(s["claims"] for s in scores)
        rates = [s["faithfulness"] for s in scores if s["faithfulness"] is not None]
        block = {
            "faithfulness_answers": len(scores),
            "claims": claims,
            **{key: sum(s[key] for s in scores) for key in ("supported", "contradicted", "not_found", "unverified")},
            "faithfulness_micro": sum(s["supported"] for s in scores) / claims if claims else None,
            "faithfulness_macro": sum(rates) / len(rates) if rates else None,
            "behavior_answers": len(behavior),
            "behavior_passed": sum(b["passed"] for b in behavior),
            "answer_cost_usd": _total(r.get(system, {}).get("cost_usd") for r in answers.values()),
            "judge_cost_usd": _total(j[system].get("cost_usd") for j in judged.values()),
            "errors": sum(1 for r in answers.values() if r.get(system, {}).get("error")),
        }
        if system == "chat":
            cited = sum(s["cited_claims"] for s in scores)
            block.update(
                cited_claims=cited,
                cited_supported=sum(s["cited_supported"] for s in scores),
                cited_faithfulness=sum(s["cited_supported"] for s in scores) / cited if cited else None,
            )
        summary[system] = block
    return summary


def _total(values) -> float:
    return round(sum(v for v in values if v), 4)


def print_report(summary: dict) -> None:
    def pct(value):
        return "-" if value is None else f"{value:.0%}"

    print(f"\n{summary['answered']}/{summary['questions']} answered, {summary['judged']} judged by {summary['judge']}")
    if summary["not_answered"]:
        print("not answered:", summary["not_answered"])
    print(f"{'':10} {'claims':>6} {'supported':>9} {'contra':>6} {'not found':>9} {'unverif':>7} {'faithful':>8} "
          f"{'cited':>6} {'behavior':>8} {'cost':>7}")
    for system in SYSTEMS:
        s = summary[system]
        behavior = f"{s['behavior_passed']}/{s['behavior_answers']}" if s["behavior_answers"] else "-"
        print(
            f"{system:10} {s['claims']:>6} {s['supported']:>9} {s['contradicted']:>6} {s['not_found']:>9} "
            f"{s['unverified']:>7} {pct(s['faithfulness_micro']):>8} {pct(s.get('cited_faithfulness')):>6} "
            f"{behavior:>8} ${s['answer_cost_usd'] + s['judge_cost_usd']:>6.2f}"
        )
