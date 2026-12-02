"""The research build loop (RESEARCH_SPEC.md section 8.2).

A hand-written tool loop, so the backend controls budgets, logging and validation. The model researches with
the tools in tools.py and ends the build by calling the strict `submit_result` tool. The submission is
validated (Pydantic), checked against the contest type, and verified against the stored source text
(verify.py). A submission that loses more than 30% of its claims gets one retry with the list of failed
quotes. The accepted result gets sources with leans, a balance summary, and build metadata, and is stored.

The tool list, system prompt, thinking and effort settings are the same on every request, so each turn reads
the previous turn's prefix from the prompt cache.
"""

import asyncio
import os
import time
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Protocol
from urllib.parse import urlsplit

from pydantic import ValidationError

from app.research.lean import LeanTable, default_table
from app.research.models import SCHEMA_VERSION, ResearchDraft, ResearchResult
from app.research.prompts import (
    BUILD_SYSTEM,
    NUDGE_SUBMIT,
    PROMPT_VERSION,
    build_request,
    candidate_mismatch,
    contest_type_mismatch,
    invalid_submission,
    retry_submission,
)
from app.research.search import SearchProvider
from app.research.store import CachingFetcher, ResearchStore
from app.research.tools import SUBMIT_RESULT, TOOL_DEFINITIONS, Budgets, ResearchTools
from app.research.verify import (
    VerificationReport,
    compute_balance,
    finish_unverified,
    run_sources,
    survey_topic_ids,
    verify_result,
)

MODEL = os.environ.get("KYV_RESEARCH_MODEL", "claude-opus-5-5")
EFFORT = "high"
MAX_TOKENS = 32_000
BETAS = ["server-side-fallback-2026-07-01"]
MAX_TURNS = 40
MAX_NUDGES = 2
MAX_INVALID_SUBMISSIONS = 2
TURNS_AFTER_BUDGET = 2
HARD_TIMEOUT_SECONDS = 600.0  # 4-minute research budget + a final submission that took 157 s live
MAX_FAILED_CITATIONS_SHOWN = 40
BUDGET_GAP = "Research stopped at the budget limit."

# USD per million tokens: input, output, cache read, 5-minute cache write.
PRICES = {"claude-opus-5-5": (4.0, 20.0, 0.20, 5.0), "claude-sonnet-5-5": (2.0, 10.0, 0.10, 2.5)}

MODEL_REFUSED = "MODEL_REFUSED"
MODEL_ERROR = "MODEL_ERROR"
RESEARCH_FAILED = "RESEARCH_FAILED"
RESEARCH_UNAVAILABLE = "RESEARCH_UNAVAILABLE"


class ResearchError(Exception):
    def __init__(self, code: str, detail: str = ""):
        super().__init__(f"{code}: {detail}" if detail else code)
        self.code = code
        self.detail = detail


class ModelClient(Protocol):
    async def create(self, **params) -> Any:
        """One Messages API call. Returns the final message (content, stop_reason, stop_details, usage, model)."""


class AnthropicModel:
    """ModelClient on the Anthropic SDK. Streams each request (long outputs would otherwise risk HTTP timeouts)
    and returns the final message."""

    def __init__(self, client=None):
        import anthropic

        self._anthropic = anthropic
        self._client = client or anthropic.AsyncAnthropic()

    async def create(self, **params):
        try:
            async with self._client.beta.messages.stream(**params) as stream:
                return await stream.get_final_message()
        except self._anthropic.AuthenticationError as exc:
            raise ResearchError(RESEARCH_UNAVAILABLE, "Anthropic API key missing or invalid") from exc
        except self._anthropic.APIStatusError as exc:
            raise ResearchError(MODEL_ERROR, f"HTTP {exc.status_code}: {_api_message(exc)}") from exc
        except self._anthropic.APIError as exc:
            raise ResearchError(MODEL_ERROR, type(exc).__name__) from exc


@dataclass
class BuildOutcome:
    run_id: str
    result: dict
    report: VerificationReport


@dataclass
class Usage:
    input_tokens: int = 0
    output_tokens: int = 0
    cache_read_input_tokens: int = 0
    cache_creation_input_tokens: int = 0
    requests: int = 0

    def add(self, usage) -> None:
        self.requests += 1
        for name in ("input_tokens", "output_tokens", "cache_read_input_tokens", "cache_creation_input_tokens"):
            setattr(self, name, getattr(self, name) + (getattr(usage, name, 0) or 0))

    def cost(self, model: str) -> float | None:
        prices = PRICES.get(model)
        if prices is None:
            return None
        p_in, p_out, p_read, p_write = prices
        total = (
            self.input_tokens * p_in
            + self.output_tokens * p_out
            + self.cache_read_input_tokens * p_read
            + self.cache_creation_input_tokens * p_write
        )
        return round(total / 1_000_000, 4)


@dataclass
class _State:
    nudges: int = 0
    invalid: int = 0
    retried: bool = False
    turns_after_budget: int = 0
    served_by: str = ""
    report: VerificationReport | None = None
    dropped: list = field(default_factory=list)
    news_unmatched: list = field(default_factory=list)  # candidate news entries that named no fetched page


class ResearchAgent:
    def __init__(
        self,
        *,
        model_client: ModelClient,
        store: ResearchStore,
        search: SearchProvider,
        fetcher: CachingFetcher,
        lean: LeanTable | None = None,
        topic_ids: Iterable[str] | None = None,
        budgets: Budgets = Budgets(),
        model: str = MODEL,
        effort: str = EFFORT,
        max_turns: int = MAX_TURNS,
        hard_timeout: float = HARD_TIMEOUT_SECONDS,
        clock: Callable[[], float] = time.monotonic,
        now: Callable[[], str] = lambda: datetime.now(timezone.utc).isoformat(),
    ):
        self.model_client = model_client
        self.store = store
        self.search = search
        self.fetcher = fetcher
        self.lean = lean or default_table()
        self.topic_ids = list(topic_ids) if topic_ids is not None else survey_topic_ids()
        self.budgets = budgets
        self.model = model
        self.effort = effort
        self.max_turns = max_turns
        self.hard_timeout = hard_timeout
        self.clock = clock
        self.now = now

    def request_params(self, messages: list) -> dict:
        """Everything but `messages` is constant, so the cached prefix survives from turn to turn."""
        return {
            "model": self.model,
            "max_tokens": MAX_TOKENS,
            "system": BUILD_SYSTEM,
            "tools": TOOL_DEFINITIONS,
            "messages": messages,
            "thinking": {"type": "adaptive"},
            "output_config": {"effort": self.effort},
            "cache_control": {"type": "ephemeral"},
            "betas": BETAS,
            "fallbacks": "default",
        }

    async def build(self, contest: dict) -> BuildOutcome:
        """Research one contest record (contests.get_contest) and store the result."""
        run_id = await asyncio.to_thread(self.store.start_run, "build", contest["id"], PROMPT_VERSION, self.model)
        tools = ResearchTools(
            store=self.store, run_id=run_id, contest=contest, search=self.search, fetcher=self.fetcher,
            lean=self.lean, budgets=self.budgets, clock=self.clock,
        )
        usage, state = Usage(), _State(served_by=self.model)
        try:
            async with asyncio.timeout(self.hard_timeout):
                result, report = await self._loop(contest, run_id, tools, usage, state)
        except TimeoutError:
            await self._fail(run_id, tools, usage, state, RESEARCH_FAILED, "build timed out")
            raise ResearchError(RESEARCH_FAILED, "build timed out") from None
        except ResearchError as exc:
            await self._fail(run_id, tools, usage, state, exc.code, exc.detail)
            raise
        except BaseException:
            await self._fail(run_id, tools, usage, state, "INTERNAL_ERROR", "")
            raise
        await asyncio.to_thread(
            self.store.save_result, contest["id"], run_id, PROMPT_VERSION, result["model"], result
        )
        await asyncio.to_thread(
            self.store.finish_run, run_id, "succeeded", tools.tool_calls, self._usage_dict(usage, state, tools),
            usage.cost(self.model), [d.as_dict() for d in report.dropped],
        )
        return BuildOutcome(run_id, result, report)

    async def _loop(self, contest, run_id, tools, usage, state) -> tuple[dict, VerificationReport]:
        if contest["type"] == "candidate" and not contest.get("candidates"):
            raise ResearchError(RESEARCH_FAILED, "the contest record lists no candidates")
        messages: list = [{"role": "user", "content": build_request(contest["id"], tools.before)}]
        for _ in range(self.max_turns):
            response = await self.model_client.create(**self.request_params(messages))
            usage.add(response.usage)
            state.served_by = getattr(response, "model", None) or state.served_by
            if response.stop_reason == "refusal":
                details = getattr(response, "stop_details", None)
                raise ResearchError(MODEL_REFUSED, str(getattr(details, "category", "") or ""))
            if response.stop_reason == "max_tokens":
                raise ResearchError(MODEL_ERROR, "response hit max_tokens")
            messages.append({"role": "assistant", "content": response.content})
            if tools.must_finish:
                state.turns_after_budget += 1
                if state.turns_after_budget > TURNS_AFTER_BUDGET:
                    raise ResearchError(RESEARCH_FAILED, "no result submitted after the budget was used up")
            if response.stop_reason == "pause_turn":
                continue
            calls = [block for block in response.content if block.type == "tool_use"]
            if not calls:
                state.nudges += 1
                if state.nudges > MAX_NUDGES:
                    raise ResearchError(RESEARCH_FAILED, "the model did not submit a result")
                messages.append({"role": "user", "content": NUDGE_SUBMIT})
                continue
            submit = next((call for call in calls if call.name == SUBMIT_RESULT), None)
            if submit is not None:
                accepted, feedback = await self._judge(contest, run_id, tools, state, submit.input)
                if accepted is not None:
                    return accepted, state.report
                results = [
                    _tool_result(call.id, feedback if call is submit else "Not run: a result was submitted in the same turn.", True)
                    for call in calls
                ]
            else:
                outcomes = await asyncio.gather(*(tools.run(call.name, call.input) for call in calls))
                results = [_tool_result(call.id, o.content, o.is_error) for call, o in zip(calls, outcomes)]
            messages.append({"role": "user", "content": results})
        raise ResearchError(RESEARCH_FAILED, f"no result after {self.max_turns} turns")

    async def _judge(self, contest, run_id, tools, state, submission) -> tuple[dict | None, str]:
        """(result, "") when the submission is accepted, otherwise (None, feedback for the model)."""
        try:
            draft = ResearchDraft.model_validate(submission)
        except ValidationError as exc:
            return self._invalid(state, invalid_submission(_errors(exc)))
        expected = contest["type"]
        filled = {"candidate": draft.candidate is not None, "measure": draft.measure is not None}
        if draft.contest_type != expected or not filled[expected] or filled["measure" if expected == "candidate" else "candidate"]:
            return self._invalid(state, contest_type_mismatch(expected))
        if expected == "candidate":
            problem = _candidate_problem(contest, [p.candidate_id for p in draft.candidate.candidates])
            if problem:
                return self._invalid(state, candidate_mismatch(problem, contest["candidates"]))
        duplicates = _duplicate_claim_ids(submission)
        if duplicates:
            return self._invalid(state, invalid_submission(f"claim IDs must be unique; repeated: {', '.join(duplicates)}."))

        sources = await asyncio.to_thread(run_sources, self.store, run_id)
        if not sources:
            raise ResearchError(RESEARCH_FAILED, "no page was fetched")
        body = draft.model_dump(exclude={"source_kinds"})
        verified, report = verify_result(body, sources, self.topic_ids)
        state.report = report
        if report.needs_retry or report.kept_claims == 0:
            if not state.retried:
                state.retried = True
                failed = report.failed_citations[:MAX_FAILED_CITATIONS_SHOWN]
                return None, retry_submission(failed, len(report.dropped), report.total_claims)
            if report.kept_claims == 0:
                raise ResearchError(RESEARCH_FAILED, "no claim could be verified")
            verified = finish_unverified(verified, report)
        model_kinds = {label.source_id: label.kind for label in draft.source_kinds}
        return await self._assemble(contest, run_id, tools, state, verified, model_kinds), ""

    def _invalid(self, state: _State, feedback: str) -> tuple[None, str]:
        state.invalid += 1
        if state.invalid > MAX_INVALID_SUBMISSIONS:
            raise ResearchError(RESEARCH_FAILED, "the submission did not match the schema")
        return None, feedback

    async def _assemble(self, contest, run_id, tools, state, verified: dict, model_kinds: dict) -> dict:
        stored = {s.source_id: s for s in await asyncio.to_thread(self.store.sources_for_run, run_id)}
        candidate = verified.get("candidate")
        if candidate:
            # The contest record is the official ballot: its order, names and parties win over the model's.
            order = {p["id"]: i for i, p in enumerate(contest["candidates"])}
            record = {p["id"]: p for p in contest["candidates"]}
            candidate["candidates"].sort(key=lambda p: order[p["candidate_id"]])
            for person in candidate["candidates"]:
                official = record[person["candidate_id"]]
                person["name"] = official["name"]
                person["party"] = official.get("party") or person["party"]
                person["news"], unmatched = news_ids(person["news"], stored)
                state.news_unmatched.extend(unmatched)
        measure = verified.get("measure")
        if measure:
            measure["topic_ids"] = list(dict.fromkeys([*measure["topic_ids"], *_claim_topics(measure)]))
        used = set(_cited_ids(verified)) | {sid for p in (candidate or {}).get("candidates", []) for sid in p["news"]}

        sources, meta = [], {}
        for source_id in sorted(used, key=_source_number):
            record = source_record(source_id, stored[source_id].page, self.lean, model_kinds.get(source_id))
            meta[source_id] = {"kind": record["kind"], "lean": record["lean"]}
            sources.append(record)

        gaps = list(verified.get("gaps") or [])
        if tools.budget_hit and not any(g["about"] == BUDGET_GAP for g in gaps):
            gaps.append({"about": BUDGET_GAP, "searched_for": f"{tools.budget_hit} budget"})
        result = {
            "schema_version": SCHEMA_VERSION,
            "contest_id": contest["id"],
            "contest_type": contest["type"],
            "built_at": self.now(),
            "prompt_version": PROMPT_VERSION,
            "model": state.served_by,
            "candidate": candidate,
            "measure": measure,
            "gaps": gaps,
            "conflicts": verified.get("conflicts") or [],
            "balance": compute_balance(verified, meta),
            "sources": sources,
            # Before the cutoff there is no result to report, whatever a page said.
            "outcome": None if tools.before else verified.get("outcome"),
            "sources_before": tools.before.isoformat() if tools.before else None,
        }
        return ResearchResult.model_validate(result).model_dump(mode="json")

    async def _fail(self, run_id, tools, usage, state, code: str, detail: str) -> None:
        dropped = [d.as_dict() for d in state.report.dropped] if state.report else []
        await asyncio.to_thread(
            self.store.finish_run, run_id, "failed", tools.tool_calls, self._usage_dict(usage, state, tools),
            usage.cost(self.model), dropped, f"{code}: {detail}" if detail else code,
        )

    def _usage_dict(self, usage: Usage, state: _State, tools: ResearchTools) -> dict:
        return {
            "requests": usage.requests,
            "input_tokens": usage.input_tokens,
            "output_tokens": usage.output_tokens,
            "cache_read_input_tokens": usage.cache_read_input_tokens,
            "cache_creation_input_tokens": usage.cache_creation_input_tokens,
            "searches": tools.searches,
            "pages": len(tools._urls),
            "served_by": state.served_by,
            "news_unmatched": state.news_unmatched,
        }


def source_record(source_id: str, page, lean: LeanTable, model_kind: str | None = None) -> dict:
    """A `Source` for the result or the chat's sources panel: the page's metadata, its kind (the lean table's
    when the domain is in it, otherwise the model's) and its AllSides lean with provenance. The outlet is the
    lean table's name when the domain is in it: page metadata gives names like "Denvergazette"."""
    target = page.final_url or page.url
    info = lean.lookup(target)
    return {
        "id": source_id, "url": target, "title": page.title, "outlet": info.outlet or page.outlet, "domain": page.domain,
        "kind": lean.source_meta(target, model_kind)["kind"], "lean": info.lean, "lean_provenance": info.provenance,
        "lean_url": info.rating_url, "published_at": page.published_at, "retrieved_at": page.retrieved_at,
    }


def _api_message(exc) -> str:
    """The API's error message (no request content), shortened for the run log."""
    body = getattr(exc, "body", None)
    message = body.get("error", {}).get("message") if isinstance(body, dict) else None
    return (message or str(exc))[:300]


def _tool_result(tool_use_id: str, content: str, is_error: bool) -> dict:
    block = {"type": "tool_result", "tool_use_id": tool_use_id, "content": content}
    if is_error:
        block["is_error"] = True
    return block


def _errors(exc: ValidationError, limit: int = 10) -> str:
    parts = [f"{'.'.join(map(str, e['loc']))}: {e['msg']}" for e in exc.errors()[:limit]]
    return "; ".join(parts) + "."


def _cited_ids(value) -> Iterable[str]:
    if isinstance(value, dict):
        if isinstance(value.get("citations"), list) and isinstance(value.get("text"), str):
            for citation in value["citations"]:
                yield citation["source_id"]
        for item in value.values():
            yield from _cited_ids(item)
    elif isinstance(value, list):
        for item in value:
            yield from _cited_ids(item)


def _candidate_problem(contest: dict, submitted: list[str]) -> str:
    """Every candidate in the record exactly once, by the record's candidate_id. "" when that holds."""
    known = [p["id"] for p in contest["candidates"]]
    unknown = [cid for cid in submitted if cid not in known]
    repeated = sorted({cid for cid in submitted if submitted.count(cid) > 1})
    missing = [cid for cid in known if cid not in submitted]
    problems = []
    if unknown:
        problems.append(f"unknown candidate_id: {', '.join(unknown)}")
    if repeated:
        problems.append(f"repeated candidate_id: {', '.join(repeated)}")
    if missing:
        problems.append(f"missing candidates: {', '.join(missing)}")
    return "; ".join(problems)


def _claim_topics(measure: dict) -> list[str]:
    topics = []
    for key in ("summary", "yes_effect", "no_effect", "fiscal_impact", "arguments_for", "arguments_against"):
        for claim in measure[key]:
            topics.extend(claim["topic_ids"])
    for key in ("supporters", "opponents"):
        for party in measure[key]:
            for claim in party["claims"]:
                topics.extend(claim["topic_ids"])
    return topics


def _duplicate_claim_ids(draft: dict) -> list[str]:
    seen, repeated = set(), []
    for claim_id in _claim_ids(draft):
        if claim_id in seen and claim_id not in repeated:
            repeated.append(claim_id)
        seen.add(claim_id)
    return repeated


def _claim_ids(value) -> Iterable[str]:
    if isinstance(value, dict):
        if isinstance(value.get("citations"), list) and isinstance(value.get("text"), str):
            yield value.get("id", "")
        for item in value.values():
            yield from _claim_ids(item)
    elif isinstance(value, list):
        for item in value:
            yield from _claim_ids(item)


def _url_key(url: str) -> str:
    """A URL compared loosely: no scheme, "www.", fragment or trailing slash, host in lowercase."""
    parts = urlsplit(url.strip())
    host = parts.netloc.lower().removeprefix("www.")
    query = f"?{parts.query}" if parts.query else ""
    return f"{host}{parts.path.rstrip('/')}{query}"


def news_ids(entries: list[str], stored: dict) -> tuple[list[str], list[str]]:
    """A candidate's news list as source IDs of pages this build fetched, in order and without repeats, plus
    the entries that matched none. The prompt asks for source IDs; a URL (as fetched or after redirects) or
    a bracketed ID such as "[s3]" is mapped to its ID, so one formatting slip does not empty the list."""
    by_url = {}
    for source_id, source in stored.items():
        for url in (source.page.url, source.page.final_url):
            by_url.setdefault(_url_key(url), source_id)
    kept, unmatched = [], []
    for entry in entries:
        value = entry.strip().strip("[]").strip()
        source_id = value if value in stored else (by_url.get(_url_key(value)) if "/" in value else None)
        if source_id:
            kept.append(source_id)
        else:
            unmatched.append(entry)
    return list(dict.fromkeys(kept)), unmatched


def _source_number(source_id: str) -> tuple[int, str]:
    digits = source_id[1:]
    return (int(digits), source_id) if digits.isdigit() else (1 << 30, source_id)
