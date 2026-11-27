"""Research agent tools: schemas, input checks, budgets and dispatch (RESEARCH_SPEC.md sections 8.3 and 8.5).

The research tools are strict and return a JSON string. submit_result is not strict: its schema (the whole
ResearchDraft) compiles to a grammar the API rejects as too large, even split into separate measure and
candidate tools (live check 2026-11-14). The schema is still sent to guide the model, and the agent validates
the submission with Pydantic and sends errors back. A failing tool returns is_error with a short reason; nothing
raises out of the loop. `submit_result` is defined here so the tool list is complete and byte-stable, but
the agent handles it (agent.py), because submitting ends the build.
"""

import asyncio
import json
import time
from dataclasses import dataclass, field
from datetime import date
from typing import Literal

from pydantic import BaseModel, ConfigDict, ValidationError

from app.research.cutoff import later_date_in, published_after, sources_before
from app.research.fetch import FetchError, FetchedPage
from app.research.lean import LeanTable
from app.research.models import ResearchDraft, strict_schema
from app.research.search import MAX_QUERY_CHARS, SearchError, SearchProvider
from app.research.store import CachingFetcher, ResearchStore

SUBMIT_RESULT = "submit_result"
BUDGET_EXCEEDED = "BUDGET_EXCEEDED"
BAD_INPUT = "BAD_INPUT"
UNKNOWN_TOOL = "UNKNOWN_TOOL"
UNKNOWN_CONTEST = "UNKNOWN_CONTEST"
AFTER_CUTOFF = "AFTER_CUTOFF"

FINISH_NOW = "Stop researching and call submit_result now with what you have. Add a gap for anything you could not cover."
TOOL_LIMIT = "Continue with the other tools and the pages you have, or call submit_result."


@dataclass(frozen=True)
class Budgets:
    tool_calls: int = 30  # every research tool call (submit_result not counted)
    searches: int = 10  # search_web calls
    pages: int = 15  # distinct URLs passed to fetch_page; more windows of a page already read are free
    seconds: float = 240.0  # wall clock from the start of the build


@dataclass(frozen=True)
class ToolOutcome:
    content: str
    is_error: bool = False


# ---------------------------------------------------------------- inputs


class _Input(BaseModel):
    model_config = ConfigDict(extra="forbid")


class GetContestInput(_Input):
    contest_id: str


class SearchWebInput(_Input):
    query: str
    recency: Literal["any", "year", "month"]


class FetchPageInput(_Input):
    url: str
    start: int | None
    find: str | None


class GetSourceLeanInput(_Input):
    url_or_domain: str


def _tool(name: str, description: str, model: type[BaseModel], strict: bool = True) -> dict:
    return {"name": name, "description": description, "strict": strict, "input_schema": strict_schema(model)}


# Sorted by name and built once, so the tools prefix is byte-identical on every request (prompt caching).
TOOL_DEFINITIONS: list[dict] = sorted(
    [
        _tool(
            "fetch_page",
            "Read a web page or PDF and register it as a citable source. Returns source_id (cite it as given), "
            "metadata, the source's kind and lean, and one window of up to 40,000 characters of text starting at "
            "`start` (null means 0). When next_start is not null there is more text: call again with "
            "start = next_start. With `find`, the result lists every position of that phrase (case-insensitive) "
            "and the window starts 500 characters before the first match at or after `start`, so you can jump to "
            "a section of a long document such as the Blue Book. Pass null for find to read normally. Reading "
            "more windows of a page you already fetched does not use the page budget.",
            FetchPageInput,
        ),
        _tool(
            "get_contest",
            "The official record for the contest being researched: type, title, number or office, district, "
            "candidates, and official URLs to start from. Call this first.",
            GetContestInput,
        ),
        _tool(
            "get_source_lean",
            "Kind and political lean of a source, from AllSides Media Bias Ratings. Takes a URL or a domain. "
            "lean 'unrated' means no rating exists, not center. kind null means the domain is not in the table.",
            GetSourceLeanInput,
        ),
        _tool(
            "search_web",
            "Web search. Returns up to 8 results with title, url, domain, snippet, published_at, and the "
            "source's kind and lean. Snippets are not citable: fetch a page before citing it. recency limits "
            f"results to the past year or month. Queries over {MAX_QUERY_CHARS} characters are rejected.",
            SearchWebInput,
        ),
        _tool(
            SUBMIT_RESULT,
            "Submit the finished research. Call once, when you are done researching. Every claim needs at least "
            "one citation whose quote is copied exactly from the text of a fetched source (20 to 400 "
            "characters). Code checks every quote against the source text and removes claims that do not match. "
            "Fill `candidate` for a candidate contest or `measure` for a measure, and set the other to null. "
            "List a kind for each source you cite in source_kinds. Follow the input schema exactly: every field "
            "is required, with null or an empty list when there is nothing to report.",
            ResearchDraft,
            strict=False,
        ),
    ],
    key=lambda tool: tool["name"],
)

RESEARCH_TOOLS = {tool["name"] for tool in TOOL_DEFINITIONS} - {SUBMIT_RESULT}


# ---------------------------------------------------------------- dispatch


@dataclass
class _Read:
    page_id: int
    source_id: str
    page: FetchedPage


@dataclass
class ResearchTools:
    """The tools for one build. Holds the run's budgets and the pages it has read."""

    store: ResearchStore
    run_id: str
    contest: dict
    search: SearchProvider
    fetcher: CachingFetcher
    lean: LeanTable
    budgets: Budgets = field(default_factory=Budgets)
    clock: callable = time.monotonic
    before: date | None = field(default_factory=sources_before)  # only sources from before this date
    today: callable = date.today

    tool_calls: int = 0
    searches: int = 0
    budget_hit: str | None = None  # the first budget used up, for the gap in the result
    must_finish: bool = False  # the tool call or time budget is used up: every research tool now fails
    _urls: set = field(default_factory=set)
    _reads: dict = field(default_factory=dict)

    def __post_init__(self) -> None:
        self._started = self.clock()

    async def run(self, name: str, tool_input: dict) -> ToolOutcome:
        """Run one tool call. Budget checks happen before the first await, so concurrent calls from one
        model turn are counted in the order the model made them."""
        if name not in RESEARCH_TOOLS:
            return _error(UNKNOWN_TOOL, f"{name} is not a tool")
        over = self._reserve(name, tool_input)
        if over:
            advice = FINISH_NOW if self.must_finish else TOOL_LIMIT
            return _error(BUDGET_EXCEEDED, f"{over} budget used up. {advice}")
        try:
            if name == "get_contest":
                return self._get_contest(GetContestInput.model_validate(tool_input))
            if name == "get_source_lean":
                return _ok(self.lean.lookup(GetSourceLeanInput.model_validate(tool_input).url_or_domain).for_model())
            if name == "search_web":
                return await self._search_web(SearchWebInput.model_validate(tool_input))
            return await self._fetch_page(FetchPageInput.model_validate(tool_input))
        except ValidationError as exc:
            return _error(BAD_INPUT, "; ".join(f"{'.'.join(map(str, e['loc']))}: {e['msg']}" for e in exc.errors()))

    def _reserve(self, name: str, tool_input: dict) -> str | None:
        if self.clock() - self._started > self.budgets.seconds:
            return self._hit("time", finish=True)
        if self.tool_calls >= self.budgets.tool_calls:
            return self._hit("tool call", finish=True)
        if name == "search_web":
            if self.searches >= self.budgets.searches:
                return self._hit("search")
            self.searches += 1
        if name == "fetch_page":
            url = str(tool_input.get("url", "")).strip()
            if url not in self._urls:
                if len(self._urls) >= self.budgets.pages:
                    return self._hit("page")
                self._urls.add(url)
        self.tool_calls += 1
        return None

    def _hit(self, which: str, finish: bool = False) -> str:
        self.budget_hit = self.budget_hit or which
        self.must_finish = self.must_finish or finish
        return which

    def _get_contest(self, args: GetContestInput) -> ToolOutcome:
        if args.contest_id != self.contest["id"]:
            return _error(UNKNOWN_CONTEST, f"this build researches {self.contest['id']} only")
        return _ok(self.contest)

    async def _search_web(self, args: SearchWebInput) -> ToolOutcome:
        query = " ".join(args.query.split())
        if not query or len(query) > MAX_QUERY_CHARS:
            return _error(BAD_INPUT, f"query must be 1 to {MAX_QUERY_CHARS} characters")
        try:
            results = await self.search.search(query, args.recency, before=self.before)
        except SearchError as exc:
            return _error(exc.code, "search failed; try again later or continue from pages you know")
        out = []
        for result in results:
            info = self.lean.lookup(result.url)
            out.append({**result.as_dict(), "kind": info.kind, "lean": info.lean})
        return _ok({"query": query, "results": out})

    async def _fetch_page(self, args: FetchPageInput) -> ToolOutcome:
        url = args.url.strip()
        start = args.start or 0
        if start < 0:
            return _error(BAD_INPUT, "start must be 0 or more")
        read = await self._open(url)
        if isinstance(read, ToolOutcome):
            return read
        found, start = _find(read, args.find, start)
        info = self.lean.lookup(read.page.final_url or read.page.url)
        body = {"source_id": read.source_id, **read.page.for_model(start), "kind": info.kind, "lean": info.lean}
        if found is not None:
            body["find"] = found
        return _ok(body)

    async def _open(self, url: str) -> "_Read | ToolOutcome":
        """The page behind a URL, fetched once per run and registered as a source. An error outcome when the
        fetch fails."""
        read = self._reads.get(url)
        if read is None:
            try:
                page_id, page = await self.fetcher.fetch(url)
            except FetchError as exc:
                return _error(exc.code, exc.detail or "could not fetch this URL")
            late = self._after_cutoff(page)
            if late:
                self._urls.discard(url)  # a page refused for its date does not use the page budget
                return _error(AFTER_CUTOFF, f"{late}. Use only sources from before {self.before.isoformat()}.")
            source_id = await asyncio.to_thread(self.store.register_source, self.run_id, page_id)
            read = self._reads[url] = _Read(page_id, source_id, page)
        return read

    def _after_cutoff(self, page: FetchedPage) -> str:
        """Why a page is too late to use, or "" (RESEARCH_SPEC.md section 8.8)."""
        if self.before is None:
            return ""
        if published_after(page.published_at, self.before):
            return f"this page was published {page.published_at[:10]}"
        later = later_date_in(f"{page.title}\n{page.text}", self.before, self.today())
        if later:
            return f"this page mentions {later.isoformat()}, after the research date"
        return ""


def _find(read: _Read, phrase: str | None, start: int) -> tuple[dict | None, int]:
    """fetch_page's `find`: the match positions, and the window start moved to the first match at or after
    `start` (unchanged when there is none)."""
    if not phrase:
        return None, start
    found = read.page.find(phrase, after=start)
    if found["next_match_start"] is not None:
        start = found["next_match_start"]
    return found, start


def _ok(body) -> ToolOutcome:
    return ToolOutcome(json.dumps(body, ensure_ascii=False))


def _error(code: str, detail: str) -> ToolOutcome:
    return ToolOutcome(f"{code}: {detail}", is_error=True)
