"""The chatbot (RESEARCH_SPEC.md section 9).

POST /chat streams Server-Sent Events. For one question:
1. The newest stored ResearchResult for the contest is used, fresh or not, as long as it has the current
   schema. When there is none, a build runs first (rate limited like GET /research) and the stream says
   "researching" while it does.
2. The model gets the result's sources as `document` blocks with citations enabled, then the result as JSON.
   Each document is the source's stored snapshot trimmed to the passages the result quotes, each kept whole,
   with up to CONTEXT_CHARS of context around each (less when the page is quoted often). That material is the same for every question about a contest, so it
   sits in the prompt cache; the thread and the question come after it.
3. The answer streams as `delta` events. The API attaches citations to the text blocks it cites; when a cited
   block ends, its source markers (" [s3]") are streamed after it. A refusal is retried on a fallback model by
   the API (server-side fallbacks); on a stream the fallback continues from the partial text, so the client
   still sees one answer. An answer cut off at max_tokens ends with an error, not `done`.
4. Every cited passage is checked in code against the source's full stored snapshot (the same snapshot the
   build verified against). A failure is reported in `unverified_markers`, so the sources panel can flag it.
5. Each question is logged as a `chat` run with its usage and cost. The question and the answer are not stored.

The chat agent never sees the profile: the request model forbids extra fields, so a profile sent by mistake
is a 422. Searching the web when the stored material does not answer (section 9.2 step 4) is not built yet;
the model says the sources do not answer the question instead.
"""

import asyncio
import json
import logging
import os
import re
from collections.abc import AsyncIterator, Callable, Iterable
from dataclasses import dataclass
from typing import Any, Literal, Protocol

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.research.agent import (
    BETAS,
    MODEL_ERROR,
    MODEL_REFUSED,
    RESEARCH_FAILED,
    RESEARCH_UNAVAILABLE,
    ResearchError,
    Usage,
    _api_message,
)
from app.research.prompts import CHAT_PROMPT_VERSION, CHAT_SYSTEM, chat_material_intro
from app.research.service import ResearchService, ServiceError
from app.research.store import ResearchStore, StoredResult
from app.research.verify import ELLIPSIS, normalize

MODEL = os.environ.get("KYV_CHAT_MODEL", "claude-opus-5-5")
EFFORT = os.environ.get("KYV_CHAT_EFFORT", "medium")
MAX_TOKENS = 4000  # adaptive thinking plus an answer of about 200 words
MAX_QUESTION_CHARS = 500
MAX_THREAD_TURNS = 6
MAX_TURN_CHARS = 2000
CONTEXT_CHARS = 1500  # around each quoted passage, half before and half after, shrunk to fit MAX_DOCUMENT_CHARS
MAX_DOCUMENT_CHARS = 6000
EXCERPT_GAP = " [...] "
MARKER = re.compile(r" ?\[s\d+\]")  # the source markers the stream adds after cited text
SUMMARY_FIELDS = ("contest_id", "contest_type", "built_at", "candidate", "measure", "gaps", "conflicts", "balance", "outcome")

CHAT_UNAVAILABLE = "CHAT_UNAVAILABLE"
CHAT_FAILED = "CHAT_FAILED"

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------- request


class ChatTurn(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    role: Literal["user", "assistant"]
    text: str = Field(min_length=1, max_length=MAX_TURN_CHARS)


class ChatRequest(BaseModel):
    """No profile field, and extra fields are rejected (section 9.1)."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    contest_id: str = Field(min_length=1, max_length=120)
    question: str = Field(min_length=1, max_length=MAX_QUESTION_CHARS)
    thread: list[ChatTurn] = Field(default_factory=list, max_length=MAX_THREAD_TURNS)

    @model_validator(mode="after")
    def _thread_alternates(self) -> "ChatRequest":
        for index, turn in enumerate(self.thread):
            if turn.role != ("user" if index % 2 == 0 else "assistant"):
                raise ValueError("thread turns must alternate user and assistant, starting with user")
        if self.thread and self.thread[-1].role != "assistant":
            raise ValueError("thread must end with an assistant turn")
        return self


# ---------------------------------------------------------------- material


@dataclass
class Document:
    source_id: str
    block: dict
    full_text: str  # the normalized full snapshot, for checking cited passages


def quoted_passages(result: dict) -> dict[str, list[str]]:
    """Source ID -> the quotes the result cites from it, in result order."""
    quotes: dict[str, list[str]] = {}
    for claim in _claims(result):
        for citation in claim["citations"]:
            quotes.setdefault(citation["source_id"], []).append(citation["quote"])
    return quotes


def _quote_spans(normal_text: str, quotes: Iterable[str]) -> list[tuple[int, int]]:
    """Where each quote sits in a normalized snapshot. A quote with an ellipsis is located part by part."""
    spans = []
    for quote in quotes:
        for part in ELLIPSIS.split(normalize(quote)):
            part = part.lstrip(" .").rstrip()  # "here. ... the" splits as "here", ". the"
            start = normal_text.find(part) if part else -1
            if start == -1 and len(part) >= 20:  # matched only after joining hyphenated words
                start = normal_text.find(part[:40])
            if start != -1:
                spans.append((start, min(len(normal_text), start + len(part))))
    return spans


def _merge(spans: list[tuple[int, int]]) -> list[list[int]]:
    merged: list[list[int]] = []
    for start, end in sorted(spans):
        if merged and start <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], end)
        else:
            merged.append([start, end])
    return merged


def excerpt(normal_text: str, quotes: Iterable[str], context: int = CONTEXT_CHARS, limit: int = MAX_DOCUMENT_CHARS) -> str:
    """The parts of a normalized snapshot around each quote, merged where they overlap, in page order.

    Every quote the result cites is kept whole, so the model can cite each passage behind the summary. When
    the excerpt would pass `limit`, the context around the quotes shrinks instead; a page quoted at great
    length can still pass it. The start of the page when no quote can be located (for example a source
    listed only as news)."""
    spans = _quote_spans(normal_text, quotes)
    if not spans:
        return normal_text[: min(context * 2, limit)]
    half = context // 2
    while True:
        merged = _merge([(max(0, start - half), min(len(normal_text), end + half)) for start, end in spans])
        if half == 0 or sum(end - start for start, end in merged) <= limit:
            break
        half //= 2
    parts = [normal_text[start:end] for start, end in merged]
    prefix = EXCERPT_GAP.lstrip() if merged[0][0] > 0 else ""
    suffix = EXCERPT_GAP.rstrip() if merged[-1][1] < len(normal_text) else ""
    return prefix + EXCERPT_GAP.join(parts) + suffix


def build_documents(stored: StoredResult, store: ResearchStore) -> list[Document]:
    """One citable document per source in the result, from the build run's stored snapshots."""
    pages = {s.source_id: s.page for s in store.sources_for_run(stored.run_id)}
    quotes = quoted_passages(stored.result)
    documents = []
    for source in stored.result["sources"]:
        page = pages.get(source["id"])
        if page is None:
            continue
        normal = normalize(page.text)
        context = {
            "source_id": source["id"], "outlet": source["outlet"], "url": source["url"], "kind": source["kind"],
            "lean": source["lean"], "published_at": source["published_at"],
        }
        documents.append(Document(
            source_id=source["id"],
            block={
                "type": "document",
                "source": {"type": "text", "media_type": "text/plain", "data": excerpt(normal, quotes.get(source["id"], []))},
                "title": f"{source['id']}: {source['title']}"[:150],
                "context": json.dumps(context),
                "citations": {"enabled": True},
            },
            full_text=normal,
        ))
    return documents


def build_messages(contest: dict, result: dict, documents: list[Document], request: ChatRequest) -> list[dict]:
    """The material (documents, then the summary) opens the first user turn and ends at a cache breakpoint, so
    every question about this contest reads it from the cache."""
    summary = json.dumps({key: result.get(key) for key in SUMMARY_FIELDS}, separators=(",", ":"))
    material = [
        *(d.block for d in documents),
        {"type": "text", "text": f"{chat_material_intro(contest)}\n\n{summary}", "cache_control": {"type": "ephemeral"}},
    ]
    turns = [(t.role, _history_text(t)) for t in request.thread] + [("user", request.question)]
    messages = []
    for index, (role, text) in enumerate(turns):
        if index == 0:
            messages.append({"role": "user", "content": [*material, {"type": "text", "text": text}]})
        else:
            messages.append({"role": role, "content": text})
    return messages


def _history_text(turn: ChatTurn) -> str:
    """An earlier answer goes back without its [sN] markers. The stream added them after cited text; left in,
    they would teach the model to write markers itself, and those would have no citation behind them."""
    if turn.role != "assistant":
        return turn.text
    return MARKER.sub("", turn.text).strip() or turn.text


# ---------------------------------------------------------------- model client


@dataclass
class ModelEvent:
    """What the chat needs from the model's stream, independent of the SDK's event classes."""

    kind: Literal["text", "citation", "block_end", "end"]
    text: str = ""
    document_index: int | None = None
    cited_text: str = ""
    stop_reason: str | None = None
    usage: Any = None
    model: str | None = None


class ChatModel(Protocol):
    def stream(self, **params) -> AsyncIterator[ModelEvent]: ...


class AnthropicChatModel:
    """ChatModel on the Anthropic SDK's streaming helper."""

    def __init__(self, client=None):
        import anthropic

        self._anthropic = anthropic
        self._client = client or anthropic.AsyncAnthropic()

    async def stream(self, **params) -> AsyncIterator[ModelEvent]:
        errors = self._anthropic
        try:
            async with self._client.beta.messages.stream(**params) as stream:
                async for event in stream:
                    if event.type == "content_block_delta":
                        if event.delta.type == "text_delta":
                            yield ModelEvent("text", text=event.delta.text)
                        elif event.delta.type == "citations_delta":
                            citation = event.delta.citation
                            yield ModelEvent(
                                "citation", document_index=getattr(citation, "document_index", None),
                                cited_text=getattr(citation, "cited_text", "") or "",
                            )
                    elif event.type == "content_block_stop":
                        yield ModelEvent("block_end")
                final = await stream.get_final_message()
        except errors.AuthenticationError as exc:
            raise ResearchError(RESEARCH_UNAVAILABLE, "Anthropic API key missing or invalid") from exc
        except errors.APIStatusError as exc:
            raise ResearchError(MODEL_ERROR, f"HTTP {exc.status_code}: {_api_message(exc)}") from exc
        except errors.APIError as exc:
            raise ResearchError(MODEL_ERROR, type(exc).__name__) from exc
        yield ModelEvent("end", stop_reason=final.stop_reason, usage=final.usage, model=final.model)


# ---------------------------------------------------------------- agent


@dataclass
class CitedPassage:
    source_id: str | None
    quote: str
    verified: bool

    def as_dict(self) -> dict:
        return {"source_id": self.source_id, "quote": self.quote, "verified": self.verified}


def passage_found(quote: str, normal_text: str) -> bool:
    """A cited passage is verified when it appears in the full snapshot. A passage that spans two excerpts
    is checked part by part, in order."""
    parts = [p.strip() for p in normalize(quote).split("[...]") if p.strip()]
    position = 0
    for part in parts:
        index = normal_text.find(part, position)
        if index == -1:
            return False
        position = index + len(part)
    return bool(parts)


class ChatAgent:
    def __init__(self, *, model_client: ChatModel, store: ResearchStore, model: str = MODEL, effort: str = EFFORT):
        self.model_client = model_client
        self.store = store
        self.model = model
        self.effort = effort

    def request_params(self, messages: list) -> dict:
        return {
            "model": self.model,
            "max_tokens": MAX_TOKENS,
            "system": CHAT_SYSTEM,
            "messages": messages,
            "thinking": {"type": "adaptive"},
            "output_config": {"effort": self.effort},
            # A refusal is retried on a fallback model chosen by the API. Mid-answer, the fallback continues the
            # partial text on the same stream, so the deltas already sent stay valid.
            "betas": BETAS,
            "fallbacks": "default",
        }

    async def answer(self, contest: dict, stored: StoredResult, request: ChatRequest) -> AsyncIterator[tuple[str, dict]]:
        """(event name, data) pairs for the SSE stream, ending with `done` or `error`."""
        run_id = await asyncio.to_thread(self.store.start_run, "chat", contest["id"], CHAT_PROMPT_VERSION, self.model)
        usage, served_by, passages, finished = Usage(), self.model, [], False

        def finish(status: str, error: str | None = None) -> None:
            nonlocal finished
            finished = True
            # Top-level usage covers the attempt that produced the answer, so it is priced at that model's rates
            # (None when a fallback model has no price listed).
            self.store.finish_run(
                run_id, status, 0, {**_usage_dict(usage), "served_by": served_by}, usage.cost(served_by), None, error
            )

        try:
            documents = await asyncio.to_thread(build_documents, stored, self.store)
            # The chat run gets the build's s1..sN, so the evaluation can read each cited snapshot by run.
            await asyncio.to_thread(self.store.copy_sources, stored.run_id, run_id)
            yield "status", {"state": "answering"}
            block: list[str] = []  # source IDs cited by the text block being streamed
            params = self.request_params(build_messages(contest, stored.result, documents, request))
            async for event in self.model_client.stream(**params):
                if event.kind == "text":
                    yield "delta", {"text": event.text}
                elif event.kind == "citation":
                    passage = self._check(event, documents)
                    passages.append(passage)
                    if passage.source_id and passage.source_id not in block:
                        block.append(passage.source_id)
                elif event.kind == "block_end":
                    if block:
                        yield "delta", {"text": "".join(f" [{sid}]" for sid in block)}
                    block = []
                elif event.kind == "end":
                    usage.add(event.usage)
                    served_by = event.model or served_by
                    if event.stop_reason == "refusal":  # declined by the fallback model too, or none was available
                        raise ResearchError(MODEL_REFUSED, "refusal")
                    if event.stop_reason == "max_tokens":  # the answer was cut off
                        raise ResearchError(MODEL_ERROR, "response hit max_tokens")
            sources = _sources_event(stored.result, passages)
            await asyncio.to_thread(finish, "succeeded")
            yield "sources", sources
            yield "done", {}
        except ResearchError as exc:
            await asyncio.to_thread(finish, "failed", str(exc))
            code = {MODEL_REFUSED: MODEL_REFUSED, RESEARCH_UNAVAILABLE: CHAT_UNAVAILABLE}.get(exc.code, MODEL_ERROR)
            yield "error", {"code": code}
        except Exception as exc:
            logger.exception("chat run %s failed", run_id)
            await asyncio.to_thread(finish, "failed", f"INTERNAL_ERROR: {type(exc).__name__}")
            yield "error", {"code": CHAT_FAILED}
        finally:
            if not finished:  # the client went away mid-answer
                finish("failed", "client disconnected")

    @staticmethod
    def _check(event: ModelEvent, documents: list[Document]) -> CitedPassage:
        index = event.document_index
        if index is None or not 0 <= index < len(documents):
            return CitedPassage(None, event.cited_text, False)
        document = documents[index]
        return CitedPassage(document.source_id, event.cited_text, passage_found(event.cited_text, document.full_text))


def _sources_event(result: dict, passages: list[CitedPassage]) -> dict:
    by_id = {s["id"]: s for s in result["sources"]}
    cited = list(dict.fromkeys(p.source_id for p in passages if p.source_id in by_id))
    unverified = list(dict.fromkeys(p.source_id for p in passages if p.source_id and not p.verified))
    return {
        "sources": [by_id[sid] for sid in cited],
        "citations": [p.as_dict() for p in passages],
        "unverified_markers": unverified,
    }


def _usage_dict(usage: Usage) -> dict:
    return {
        "requests": usage.requests,
        "input_tokens": usage.input_tokens,
        "output_tokens": usage.output_tokens,
        "cache_read_input_tokens": usage.cache_read_input_tokens,
        "cache_creation_input_tokens": usage.cache_creation_input_tokens,
    }


def _claims(value) -> Iterable[dict]:
    if isinstance(value, dict):
        if isinstance(value.get("citations"), list) and isinstance(value.get("text"), str):
            yield value
        for item in value.values():
            yield from _claims(item)
    elif isinstance(value, list):
        for item in value:
            yield from _claims(item)


# ---------------------------------------------------------------- stream


def sse(event: str, data: dict) -> str:
    return f"event: {event}\ndata: {json.dumps(data)}\n\n"


async def chat_events(
    *,
    contest: dict,
    request: ChatRequest,
    service: ResearchService,
    agent_factory: Callable[[], ChatAgent],
    allow_build: Callable[[], bool],
) -> AsyncIterator[str]:
    """The SSE body for one question (section 9.3). Every stream ends with `done` or `error`: a failure the
    research step or the agent does not turn into a code becomes CHAT_FAILED."""
    try:
        stored = await service.cached(contest["id"])
        if stored is None:
            yield sse("status", {"state": "researching"})
            try:
                await service.get(contest["id"], allow_build=allow_build)
            except ServiceError as exc:
                yield sse("error", {"code": exc.code})
                return
            stored = await service.cached(contest["id"])
            if stored is None:
                yield sse("error", {"code": RESEARCH_FAILED})
                return
        async for name, data in agent_factory().answer(contest, stored, request):
            yield sse(name, data)
    except Exception:
        logger.exception("chat for %s failed", contest["id"])
        yield sse("error", {"code": CHAT_FAILED})
