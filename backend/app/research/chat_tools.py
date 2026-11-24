"""Web search for the chatbot (RESEARCH_SPEC.md section 9.2, step 4).

When the stored research does not answer a question, the chat agent may call `search_web` and `fetch_page`,
the same search provider, safe fetcher, page cache and lean table as a build, with a smaller budget: 3 searches
and 4 distinct pages per question.

A fetched page goes back to the model as a `search_result` block with citations enabled, so the API cites it
the same way it cites the stored documents and the code knows which page each cited passage came from. The
block's text is cut into short blocks (a few sentences each), because a search result is cited by whole
blocks. Each page is registered as a source of the chat run (continuing the build's s1..sN), and its full
snapshot is stored, so every cited passage can be checked against it and the evaluation can find it later.
New sources never change the stored ResearchResult.
"""

import re
from dataclasses import dataclass, field

from pydantic import ValidationError

from app.research.agent import source_record
from app.research.tools import (
    BAD_INPUT,
    BUDGET_EXCEEDED,
    UNKNOWN_TOOL,
    Budgets,
    FetchPageInput,
    ResearchTools,
    SearchWebInput,
    ToolOutcome,
    _error,
    _find,
    _tool,
)
from app.research.search import MAX_QUERY_CHARS
from app.research.verify import normalize

WINDOW_CHARS = 12_000  # one fetch_page window in the chat (a build reads 40,000)
BLOCK_CHARS = 600  # a citable block: whole sentences up to about this length
MAX_MATCHES_SHOWN = 10
ANSWER_NOW = "Answer now from what you have, and say what you could not find."
CHAT_BUDGETS = Budgets(tool_calls=8, searches=3, pages=4, seconds=60.0)

# Sorted by name and built once, so the tools prefix is byte-identical on every request (prompt caching).
CHAT_TOOL_DEFINITIONS: list[dict] = sorted(
    [
        _tool(
            "fetch_page",
            "Read a web page or PDF. The text comes back as a citable search result: cite it like the documents. "
            f"Returns one window of up to {WINDOW_CHARS:,} characters starting at `start` (null means 0). The "
            "result's title gives the source ID, outlet, kind, political lean, the window's position and "
            "next_start. When there is a next_start there is more text: call again with start = next_start. With "
            "`find`, the title lists the positions of that phrase (case-insensitive) and the window starts just "
            "before the first match at or after `start`. Pass null for find to read normally.",
            FetchPageInput,
        ),
        _tool(
            "search_web",
            "Web search. Returns up to 8 results with title, url, domain, snippet, published_at, and the "
            "source's kind and lean. Snippets are not citable: fetch a page to cite it. recency limits results "
            f"to the past year or month. Queries over {MAX_QUERY_CHARS} characters are rejected.",
            SearchWebInput,
        ),
    ],
    key=lambda tool: tool["name"],
)

CHAT_TOOLS = {tool["name"] for tool in CHAT_TOOL_DEFINITIONS}
_SENTENCE_END = re.compile(r"(?<=[.!?])\s+")


@dataclass
class SearchResultBlock:
    """One `search_result` block sent to the model, in request order (its search_result_index)."""

    source_id: str
    source: str  # the block's `source` field, the page URL
    blocks: list[str]


@dataclass
class ChatTools(ResearchTools):
    """search_web and fetch_page for one chat question. Holds its budgets, the pages it read, and every search
    result block it sent, so citations can be traced back to a page."""

    budgets: Budgets = CHAT_BUDGETS
    results: list[SearchResultBlock] = field(default_factory=list)
    sources: dict = field(default_factory=dict)  # source ID -> Source record, for the sources panel
    snapshots: dict = field(default_factory=dict)  # source ID -> the normalized full snapshot

    async def run(self, name: str, tool_input: dict) -> ToolOutcome:
        if name not in CHAT_TOOLS:
            return _error(UNKNOWN_TOOL, f"{name} is not a tool")
        over = self._reserve(name, tool_input)
        if over:
            return _error(BUDGET_EXCEEDED, f"{over} budget used up. {ANSWER_NOW}")
        try:
            if name == "search_web":
                return await self._search_web(SearchWebInput.model_validate(tool_input))
            return await self._fetch_page(FetchPageInput.model_validate(tool_input))
        except ValidationError as exc:
            return _error(BAD_INPUT, "; ".join(f"{'.'.join(map(str, e['loc']))}: {e['msg']}" for e in exc.errors()))

    async def _fetch_page(self, args: FetchPageInput) -> ToolOutcome:
        start = args.start or 0
        if start < 0:
            return _error(BAD_INPUT, "start must be 0 or more")
        read = await self._open(args.url.strip())
        if isinstance(read, ToolOutcome):
            return read
        found, start = _find(read, args.find, start)
        window = read.page.for_model(start, WINDOW_CHARS)
        record = source_record(read.source_id, read.page, self.lean)
        self.sources[read.source_id] = record
        self.snapshots.setdefault(read.source_id, normalize(read.page.text))
        blocks = citable_blocks(_whole_words(read.page.text, window["start"], window["start"] + len(window["text"])))
        if not blocks:
            return _error(BAD_INPUT, "no text at this position; start from 0 or use next_start")
        self.results.append(SearchResultBlock(read.source_id, record["url"], blocks))
        # A tool result that holds a search_result may hold nothing else (live check 2026-11-19), so the page's
        # details go in the title, which is not citable.
        return ToolOutcome(content=[{
            "type": "search_result",
            "source": record["url"],
            "title": result_title(read.source_id, record, window, found),
            "content": [{"type": "text", "text": block} for block in blocks],
            "citations": {"enabled": True},
        }])

    def cited(self, search_result_index: int | None, start: int | None, end: int | None) -> tuple[str | None, str | None]:
        """(source ID, the cited text as sent) for a search result citation; (None, None) when the indexes do
        not point at a block this question sent."""
        if search_result_index is None or not 0 <= search_result_index < len(self.results):
            return None, None
        result = self.results[search_result_index]
        start = start or 0
        end = end if end is not None else start + 1
        if not 0 <= start < end <= len(result.blocks):
            return result.source_id, None
        return result.source_id, " ".join(result.blocks[start:end])

    def usage(self) -> dict:
        return {"tool_calls": self.tool_calls, "searches": self.searches, "pages": len(self._urls)}


def result_title(source_id: str, record: dict, window: dict, found: dict | None) -> str:
    """The search result's title: the source ID and page title, then what fetch_page's JSON would have said."""
    end = window["start"] + len(window["text"])
    more = f"next_start {window['next_start']}" if window["next_start"] is not None else "end of page"
    parts = [
        f"{source_id}: {' '.join(record['title'].split())[:120]}",
        f"{record['outlet']}, kind {record['kind']}, lean {record['lean']}, published {record['published_at'] or 'unknown'}",
        f"characters {window['start']} to {end} of {window['total_chars']}, {more}",
    ]
    if found is not None:
        positions = ", ".join(map(str, found["matches"][:MAX_MATCHES_SHOWN])) or "none"
        parts.append(f"find {found['phrase']!r}: matches at {positions}")
    return " | ".join(parts)


def _whole_words(text: str, start: int, end: int) -> str:
    """text[start:end] without a word cut in half at either edge, so no quote starts or ends mid-word."""
    piece = text[start:end]
    if start > 0 and text[start - 1].isalnum() and piece[:1].isalnum():
        cut = re.search(r"\s", piece)
        piece = piece[cut.end():] if cut else ""
    if end < len(text) and text[end].isalnum() and piece[-1:].isalnum():
        cut = max(piece.rfind(" "), piece.rfind("\n"))
        piece = piece[:cut] if cut > 0 else ""
    return piece


def citable_blocks(text: str, size: int = BLOCK_CHARS) -> list[str]:
    """The window's text as citable blocks: whole sentences packed up to about `size` characters, never across
    a paragraph break. A sentence longer than `size` is a block of its own."""
    blocks = []
    for paragraph in re.split(r"\n\s*\n", text):
        current = ""
        for sentence in _SENTENCE_END.split(" ".join(paragraph.split())):
            if not sentence:
                continue
            if current and len(current) + 1 + len(sentence) > size:
                blocks.append(current)
                current = sentence
            else:
                current = f"{current} {sentence}" if current else sentence
        if current:
            blocks.append(current)
    return blocks
