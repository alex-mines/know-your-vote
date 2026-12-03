import json
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from app.ratelimit import RateLimiter
from app.research import chat as chat_module
from app.research.agent import MODEL_ERROR, MODEL_REFUSED, RESEARCH_UNAVAILABLE, ResearchError
from app.research.chat import (
    CHAT_FAILED,
    CHAT_UNAVAILABLE,
    EXCERPT_GAP,
    AnthropicChatModel,
    ChatAgent,
    ChatRequest,
    ModelEvent,
    _sources_event,
    excerpt,
    passage_found,
)
from app.research.fetch import FetchedPage
from app.research.prompts import CHAT_PROMPT_VERSION, CHAT_SYSTEM, NO_SEARCH_NOTE, PROMPT_VERSION
from app.research.store import ResearchStore
from app.research.verify import normalize
from tests.test_api import RESULT, FakeGeocoder, FakeHelper
from tests.test_research_api import make_service, result_for

CID = "co-2026-amendment-87"
QUOTE = "creates a graduated income tax starting in 2027."  # the quote result_for() cites from s1
SENTENCE = "Amendment 87 creates a graduated income tax starting in 2027."
PAGE_TEXT = "Filler sentence about something else. " * 100 + SENTENCE + " More filler text follows here. " * 100
USAGE = SimpleNamespace(input_tokens=100, output_tokens=50, cache_read_input_tokens=0, cache_creation_input_tokens=1000)


def text(value):
    return ModelEvent("text", text=value)


def cite(cited_text, index=0):
    return ModelEvent("citation", document_index=index, cited_text=cited_text)


END_BLOCK = ModelEvent("block_end")


def end(stop_reason="end_turn"):
    return ModelEvent("end", stop_reason=stop_reason, usage=USAGE, model="claude-opus-5-5")


ANSWER = [
    text("Amendment 87 "), END_BLOCK,
    text("creates a graduated income tax"), cite(SENTENCE), END_BLOCK,
    text("."), END_BLOCK,
    end(),
]


class FakeChatModel:
    """Replays scripted events. A ResearchError or other exception in the script is raised at that point."""

    def __init__(self, script=ANSWER):
        self.script = script
        self.calls = []

    async def stream(self, **params):
        self.calls.append(params)
        for item in self.script:
            if isinstance(item, BaseException):
                raise item
            yield item


@pytest.fixture
def store(tmp_path):
    return ResearchStore(tmp_path / "research.db")


def seed(store, contest_id=CID, page_text=PAGE_TEXT):
    """A stored build like a real one: a run, the page snapshot it registered as s1, and the result."""
    run_id = store.start_run("build", contest_id, PROMPT_VERSION, "claude-opus-5-5")
    page_id = store.save_page(FetchedPage(
        url="https://leg.colorado.gov/x", final_url="https://leg.colorado.gov/x", domain="leg.colorado.gov",
        content_type="text/html", title="Blue Book", outlet="Legislative Council", published_at=None, text=page_text,
    ))
    assert store.register_source(run_id, page_id) == "s1"
    store.save_result(contest_id, run_id, PROMPT_VERSION, "claude-opus-5-5", result_for(contest_id))
    store.finish_run(run_id, "succeeded")
    return run_id


def make_client(store, model, *, error=None, build_limit=5, chat_limit=20, configured=True):
    service, log = make_service(store, error=error)
    app = create_app(
        FakeGeocoder(RESULT), FakeHelper(), research=service,
        build_limiter=RateLimiter(limit=build_limit, window_seconds=3600),
        chat_limiter=RateLimiter(limit=chat_limit, window_seconds=600),
        chat_agent_factory=lambda: ChatAgent(model_client=model, store=store),
        chat_configured=lambda: configured,
    )
    return TestClient(app), log


def events(response):
    out = []
    for chunk in response.text.strip().split("\n\n"):
        name_line, data_line = chunk.split("\n")
        out.append((name_line.removeprefix("event: "), json.loads(data_line.removeprefix("data: "))))
    return out


def answer_text(evts):
    return "".join(data["text"] for name, data in evts if name == "delta")


def ask(client, question="What does Amendment 87 do?", **extra):
    return client.post("/chat", json={"contest_id": CID, "question": question, **extra})


def chat_runs(store):
    with store._conn() as conn:
        ids = [r[0] for r in conn.execute("SELECT run_id FROM runs WHERE kind = 'chat' ORDER BY rowid")]
    return [store.get_run(run_id) for run_id in ids]


# ---------------------------------------------------------------- the answer stream


def test_answer_streams_text_with_markers_then_sources(store):
    seed(store)
    model = FakeChatModel()
    response = ask(make_client(store, model)[0])
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/event-stream")
    evts = events(response)
    assert evts[0] == ("status", {"state": "answering"})
    assert answer_text(evts) == "Amendment 87 creates a graduated income tax [s1]."
    name, sources = evts[-2]
    assert name == "sources"
    assert [s["id"] for s in sources["sources"]] == ["s1"]
    assert sources["sources"][0]["outlet"] == "Legislative Council"
    assert sources["citations"] == [{"source_id": "s1", "quote": SENTENCE, "verified": True}]
    assert sources["unverified_markers"] == []
    assert evts[-1] == ("done", {})


def test_chat_run_is_logged_without_the_question(store):
    build_run = seed(store)
    ask(make_client(store, FakeChatModel())[0], question="Secret-ish question text?")
    [run] = chat_runs(store)
    assert (run.status, run.contest_id, run.prompt_version) == ("succeeded", CID, CHAT_PROMPT_VERSION)
    assert run.usage["cache_creation_input_tokens"] == 1000 and run.cost_usd > 0
    assert "Secret-ish" not in json.dumps(run.usage) and run.error is None
    assert [s.source_id for s in store.sources_for_run(run.run_id)] == [s.source_id for s in store.sources_for_run(build_run)]


def test_markers_follow_each_cited_block_once(store):
    seed(store)
    script = [text("Both say so"), cite(SENTENCE), cite(SENTENCE), END_BLOCK, text(" and more"), END_BLOCK, end()]
    evts = events(ask(make_client(store, FakeChatModel(script))[0]))
    assert answer_text(evts) == "Both say so [s1] and more"


def test_passage_not_in_the_snapshot_is_unverified(store):
    seed(store)
    script = [text("A claim"), cite("This sentence is not on the page at all."), END_BLOCK, end()]
    sources = dict(events(ask(make_client(store, FakeChatModel(script))[0])))["sources"]
    assert sources["unverified_markers"] == ["s1"]
    assert sources["citations"][0]["verified"] is False


def test_unknown_document_index_is_unverified_and_has_no_marker(store):
    seed(store)
    script = [text("A claim"), cite(SENTENCE, index=7), END_BLOCK, end()]
    evts = events(ask(make_client(store, FakeChatModel(script))[0]))
    assert answer_text(evts) == "A claim"
    sources = dict(evts)["sources"]
    assert sources["sources"] == [] and sources["citations"][0] == {"source_id": None, "quote": SENTENCE, "verified": False}


# ---------------------------------------------------------------- what the model gets


def test_request_has_cited_documents_then_cached_summary_then_question(store):
    seed(store)
    model = FakeChatModel()
    ask(make_client(store, model)[0], question="Who pays more?")
    [params] = model.calls
    assert params["system"] == CHAT_SYSTEM
    assert params["model"] == chat_module.MODEL and params["output_config"] == {"effort": chat_module.EFFORT}
    assert params["thinking"] == {"type": "adaptive"}
    assert params["betas"] == ["server-side-fallback-2026-07-01"] and params["fallbacks"] == "default"
    assert "tools" not in params and "output_config" in params and "format" not in params["output_config"]
    [message] = params["messages"]
    document, summary, note, question = message["content"]
    # This chat has no search, so a note after the cached material says so (q20, 2026-11-30).
    assert note == {"type": "text", "text": NO_SEARCH_NOTE} and "cache_control" not in note
    assert document["type"] == "document" and document["citations"] == {"enabled": True}
    assert document["title"] == "s1: Blue Book"
    assert json.loads(document["context"])["source_id"] == "s1"
    data = document["source"]["data"]
    assert SENTENCE in data and len(data) < len(PAGE_TEXT)
    assert summary["cache_control"] == {"type": "ephemeral"}
    assert CID in summary["text"] and '"sources"' not in summary["text"] and QUOTE in summary["text"]
    assert question == {"type": "text", "text": "Who pays more?"}


def test_thread_follows_the_material(store):
    seed(store)
    model = FakeChatModel()
    thread = [{"role": "user", "text": "Hi [s2]"}, {"role": "assistant", "text": "Hello [s1] [s3].\n\nMore [s12]"}]
    ask(make_client(store, model)[0], question="And then?", thread=thread)
    messages = model.calls[0]["messages"]
    assert [m["role"] for m in messages] == ["user", "assistant", "user"]
    assert messages[0]["content"][-1] == {"type": "text", "text": "Hi [s2]"}  # the user's own text is kept as is
    assert messages[0]["content"][-3]["cache_control"] == {"type": "ephemeral"}
    # The markers the stream added to an earlier answer are removed before it goes back to the model.
    assert messages[1:] == [{"role": "assistant", "content": "Hello.\n\nMore"}, {"role": "user", "content": "And then?"}]


def test_answer_that_is_only_markers_is_sent_unchanged(store):
    seed(store)
    model = FakeChatModel()
    thread = [{"role": "user", "text": "Hi"}, {"role": "assistant", "text": "[s1]"}]
    ask(make_client(store, model)[0], question="And then?", thread=thread)
    assert model.calls[0]["messages"][1] == {"role": "assistant", "content": "[s1]"}


def test_material_is_identical_for_every_question(store):
    seed(store)
    model = FakeChatModel()
    client = make_client(store, model)[0]
    ask(client, question="One?")
    ask(client, question="Two?", thread=[{"role": "user", "text": "One?"}, {"role": "assistant", "text": "A."}])
    first, second = (call["messages"][0]["content"][:-1] for call in model.calls)
    assert first == second


# ---------------------------------------------------------------- no stored result


def test_missing_result_is_researched_first(store):
    model = FakeChatModel([text("Answer."), END_BLOCK, end()])
    client, log = make_client(store, model)
    evts = events(ask(client))
    assert [e for e in evts if e[0] == "status"] == [("status", {"state": "researching"}), ("status", {"state": "answering"})]
    assert log == [CID] and evts[-1] == ("done", {})


def test_old_schema_result_is_researched_again(store):
    run_id = store.start_run("build", CID, PROMPT_VERSION, "m")
    store.save_result(CID, run_id, PROMPT_VERSION, "m", {**result_for(CID), "schema_version": 1})
    store.finish_run(run_id, "succeeded")
    client, log = make_client(store, FakeChatModel())
    ask(client)
    assert log == [CID]


def test_stale_prompt_version_is_answered_without_a_rebuild(store):
    run_id = store.start_run("build", CID, "research-old", "m")
    store.save_result(CID, run_id, "research-old", "m", result_for(CID))
    store.finish_run(run_id, "succeeded")
    client, log = make_client(store, FakeChatModel())
    evts = events(ask(client))
    assert log == [] and evts[0] == ("status", {"state": "answering"})


def test_failed_research_is_an_error_event_and_no_model_call(store):
    model = FakeChatModel()
    client, _ = make_client(store, model, error=ResearchError("RESEARCH_FAILED", "x"))
    evts = events(ask(client))
    assert evts == [("status", {"state": "researching"}), ("error", {"code": "RESEARCH_FAILED"})]
    assert model.calls == []


def test_unexpected_research_failure_is_an_error_event(store, monkeypatch):
    async def broken(self, contest_id):
        raise RuntimeError("database is locked")

    monkeypatch.setattr(chat_module.ResearchService, "cached", broken)
    model = FakeChatModel()
    evts = events(ask(make_client(store, model)[0]))
    assert evts == [("error", {"code": CHAT_FAILED})]
    assert model.calls == []


def test_unexpected_failure_building_the_material_is_an_error_event(store, monkeypatch):
    seed(store)

    def broken(stored, store_):
        raise KeyError("sources")

    monkeypatch.setattr(chat_module, "build_documents", broken)
    model = FakeChatModel()
    evts = events(ask(make_client(store, model)[0]))
    assert evts == [("error", {"code": CHAT_FAILED})]
    assert model.calls == []
    [run] = chat_runs(store)
    assert (run.status, run.error) == ("failed", "INTERNAL_ERROR: KeyError")


def test_build_rate_limit_is_an_error_event(store):
    client, log = make_client(store, FakeChatModel(), build_limit=0)
    assert events(ask(client))[-1] == ("error", {"code": "RATE_LIMITED"})
    assert log == []


# ---------------------------------------------------------------- model failures


@pytest.mark.parametrize(
    "failure, code",
    [
        (ResearchError(MODEL_ERROR, "HTTP 529"), MODEL_ERROR),
        (ResearchError(RESEARCH_UNAVAILABLE, "key"), CHAT_UNAVAILABLE),
        (RuntimeError("boom"), CHAT_FAILED),
    ],
)
def test_failure_after_text_keeps_partial_text_and_ends_with_error(store, failure, code):
    seed(store)
    evts = events(ask(make_client(store, FakeChatModel([text("Partial"), failure]))[0]))
    assert answer_text(evts) == "Partial"
    assert evts[-1] == ("error", {"code": code})
    assert "sources" not in dict(evts)
    [run] = chat_runs(store)
    assert run.status == "failed" and run.error


def test_refusal_is_an_error_event(store):
    seed(store)
    evts = events(ask(make_client(store, FakeChatModel([end("refusal")]))[0]))
    assert evts[-1] == ("error", {"code": MODEL_REFUSED})
    assert chat_runs(store)[0].error.startswith(MODEL_REFUSED)


def test_answer_cut_off_at_max_tokens_is_an_error_event(store):
    seed(store)
    script = [text("creates a graduated"), cite(SENTENCE), END_BLOCK, end("max_tokens")]
    evts = events(ask(make_client(store, FakeChatModel(script))[0]))
    assert answer_text(evts) == "creates a graduated [s1]"  # the client keeps the partial text
    assert evts[-1] == ("error", {"code": MODEL_ERROR})
    assert "sources" not in dict(evts) and "done" not in dict(evts)
    [run] = chat_runs(store)
    assert run.status == "failed" and "max_tokens" in run.error


def test_answer_from_a_fallback_model_is_logged_as_served_by_it(store):
    seed(store)
    fallback_end = ModelEvent("end", stop_reason="end_turn", usage=USAGE, model="claude-opus-4-8")
    script = [text("Partial "), END_BLOCK, ModelEvent("block_end"), text("rest."), END_BLOCK, fallback_end]
    evts = events(ask(make_client(store, FakeChatModel(script))[0]))
    assert answer_text(evts) == "Partial rest." and evts[-1] == ("done", {})
    [run] = chat_runs(store)
    assert run.status == "succeeded" and run.usage["served_by"] == "claude-opus-4-8"
    assert run.cost_usd is None  # no price listed for the fallback model, rather than the wrong one


async def test_client_disconnect_marks_the_run_failed(store):
    seed(store)
    agent = ChatAgent(model_client=FakeChatModel(), store=store)
    stream = agent.answer({"id": CID, "title": "Amendment 87"}, store.get_result(CID), ChatRequest(contest_id=CID, question="Q?"))
    assert await stream.__anext__() == ("status", {"state": "answering"})
    await stream.aclose()
    [run] = chat_runs(store)
    assert (run.status, run.error) == ("failed", "client disconnected")


# ---------------------------------------------------------------- request checks


def test_unknown_contest_is_404(store):
    response = make_client(store, FakeChatModel())[0].post("/chat", json={"contest_id": "co-2026-nothing", "question": "Q?"})
    assert (response.status_code, response.json()["detail"]) == (404, {"code": "UNKNOWN_CONTEST"})


def test_chat_rate_limit_is_429(store):
    seed(store)
    client = make_client(store, FakeChatModel(), chat_limit=1)[0]
    assert ask(client).status_code == 200
    response = ask(client)
    assert (response.status_code, response.json()["detail"]) == (429, {"code": "RATE_LIMITED"})


def test_missing_key_is_502(store):
    seed(store)
    model = FakeChatModel()
    response = ask(make_client(store, model, configured=False)[0])
    assert (response.status_code, response.json()["detail"]) == (502, {"code": CHAT_UNAVAILABLE})
    assert model.calls == [] and chat_runs(store) == []


@pytest.mark.parametrize(
    "body",
    [
        {"contest_id": CID, "question": "Q?", "profile": {"answers": {}}},
        {"contest_id": CID, "question": "x" * 501},
        {"contest_id": CID, "question": "   "},
        {"contest_id": CID, "question": "Q?", "thread": [{"role": "assistant", "text": "Hi"}]},
        {"contest_id": CID, "question": "Q?", "thread": [{"role": "user", "text": "Hi"}]},
        {"contest_id": CID, "question": "Q?", "thread": [{"role": "user", "text": "a"}, {"role": "assistant", "text": "b"}] * 4},
        {"contest_id": CID, "question": "Q?", "thread": [{"role": "user", "text": "a", "profile": 1}, {"role": "assistant", "text": "b"}]},
    ],
)
def test_bad_requests_are_422(store, body):
    model = FakeChatModel()
    assert make_client(store, model)[0].post("/chat", json=body).status_code == 422
    assert model.calls == []


# ---------------------------------------------------------------- excerpts and passage checks


def test_excerpt_keeps_context_around_each_quote_and_merges_overlaps():
    normal = normalize(PAGE_TEXT)
    data = excerpt(normal, [QUOTE, "Amendment 87 creates"], context=200)
    assert data.startswith("[...] ") and data.endswith(" [...]") and data.count("[...]") == 2
    assert SENTENCE in data and len(data) < 200 + len(SENTENCE) + 20


def test_excerpt_joins_separate_passages_with_a_gap_marker():
    normal = normalize("A" * 50 + " first quote is right here now. " + "B" * 5000 + " second quote is over here now. " + "C" * 50)
    data = excerpt(normal, ["first quote is right here now.", "second quote is over here now."], context=40)
    first, second = data.split(EXCERPT_GAP)
    assert "first quote" in first and "second quote" in second


def test_excerpt_shrinks_context_to_the_limit_and_falls_back_to_the_start():
    normal = normalize(PAGE_TEXT)
    assert QUOTE in excerpt(normal, [QUOTE], context=4000, limit=500)
    assert len(excerpt(normal, [QUOTE], context=4000, limit=500)) <= 500 + 2 * len(EXCERPT_GAP)
    start = excerpt(normal, ["a quote that is nowhere on this page"], context=100)
    assert normal.startswith(start) and 150 < len(start) <= 200


def test_excerpt_never_starts_or_ends_inside_a_word():
    # Live answer 2026-12-02: an excerpt cut at "taxable inc" put a marker inside the word ("inc [s3]ome").
    quote = "Taxes would go down to 4.2% or less on the first $100,000 of taxable income."
    words = " ".join(f"word{i:04d}" for i in range(400))
    normal = normalize(f"{words} {quote} {words}")
    whole_words = set(normal.split())
    for context in (100, 101, 137, 250):
        data = excerpt(normal, [quote], context=context)
        assert quote in data
        tokens = data.removeprefix("[...]").removesuffix("[...]").split()
        assert tokens[0] in whole_words and tokens[-1] in whole_words


def test_excerpt_keeps_its_cut_when_no_space_separates_the_edge_from_the_quote():
    quote = "Taxes would go down to 4.2% or less on the first $100,000 of taxable income."
    unbroken = normalize("Z" * 500 + quote + "Z" * 500)
    assert excerpt(unbroken, [quote], context=100) == f"[...] {'Z' * 50}{quote}{'Z' * 50} [...]"


def test_excerpt_merges_nearby_quotes_before_cutting_at_words():
    # Review of #19: trimming each window before merging parted two windows that overlapped by a character,
    # adding a [...] where no text was missing and dropping the word between them.
    page = normalize("aaaa " * 20 + "QUOTEONE here bbbbbbbb cc cc QUOTETWO there " + "dddd " * 20)
    for context in (22, 24):
        data = excerpt(page, ["QUOTEONE", "QUOTETWO"], context=context)
        assert "QUOTEONE here bbbbbbbb cc cc QUOTETWO" in data
        assert data.count("[...]") == 2  # only at the two outer edges


def test_start_of_page_fallback_ends_at_a_word():
    normal = normalize("alpha " * 100)
    start = excerpt(normal, ["not on the page"], context=100)
    assert start.endswith("alpha") and len(start) <= 200


def test_excerpt_keeps_every_quote_whole_when_the_page_is_quoted_often():
    # Ten quotes spread over a long page: with full context they would pass the limit many times over.
    quotes = [f"Quoted passage number {i} states a fact the summary relies on." for i in range(10)]
    normal = normalize(" ".join("Z" * 3000 + " " + quote for quote in quotes) + " " + "Z" * 3000)
    data = excerpt(normal, quotes, context=1500, limit=1000)
    assert all(quote in data for quote in quotes)
    assert all(passage_found(quote, data) for quote in quotes)
    assert len(data) < 1000 + 10 * (len(EXCERPT_GAP) + 2) + 20


def test_excerpt_locates_a_quote_with_an_ellipsis_part_by_part():
    first, second = "The first part of the passage is here.", "the second part comes much later on."
    normal = normalize("Y" * 4000 + " " + first + " " + "X" * 4000 + " " + second + " " + "W" * 4000)
    data = excerpt(normal, [f"{first} ... {second}"], context=100)
    assert first in data and second in data and len(data) < 400


def test_passage_found_across_an_excerpt_gap():
    normal = normalize(PAGE_TEXT)
    assert passage_found(SENTENCE, normal)
    assert passage_found("Filler sentence about something else. [...] Amendment 87 creates", normal)
    assert not passage_found("Amendment 87 creates [...] Filler sentence about something else.", normal[-3000:])
    assert not passage_found("", normal)


# ---------------------------------------------------------------- SDK adapter


class FakeSdkStream:
    def __init__(self, events, final):
        self.events, self.final = events, final

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    def __aiter__(self):
        async def gen():
            for event in self.events:
                yield event
        return gen()

    async def get_final_message(self):
        return self.final


async def test_sdk_events_become_model_events():
    def delta(**kw):
        return SimpleNamespace(type="content_block_delta", delta=SimpleNamespace(**kw))

    sdk_events = [
        SimpleNamespace(type="content_block_start"),
        delta(type="thinking_delta", thinking="hmm"),
        SimpleNamespace(type="content_block_stop"),
        delta(type="text_delta", text="Hi"),
        delta(type="citations_delta", citation=SimpleNamespace(document_index=0, cited_text="Quote.")),
        delta(type="citations_delta", citation=SimpleNamespace(
            type="search_result_location", search_result_index=1, start_block_index=2, end_block_index=4,
            cited_text="Page.", source="https://x", title="s5: X",
        )),
        SimpleNamespace(type="content_block_stop"),
        SimpleNamespace(type="message_stop"),
    ]
    blocks = [SimpleNamespace(type="text", text="Hi")]
    final = SimpleNamespace(stop_reason="end_turn", usage=USAGE, model="claude-opus-5-5", content=blocks)
    seen = {}

    def stream(**params):
        seen.update(params)
        return FakeSdkStream(sdk_events, final)

    client = SimpleNamespace(beta=SimpleNamespace(messages=SimpleNamespace(stream=stream)))
    out = [e async for e in AnthropicChatModel(client).stream(model="m")]
    assert [e.kind for e in out] == ["block_end", "text", "citation", "citation", "block_end", "end"]
    assert (out[1].text, out[2].document_index, out[2].cited_text) == ("Hi", 0, "Quote.")
    assert out[2].search_result_index is None
    assert (out[3].search_result_index, out[3].start_block, out[3].end_block, out[3].document_index) == (1, 2, 4, None)
    assert (out[-1].stop_reason, out[-1].model, out[-1].content) == ("end_turn", "claude-opus-5-5", blocks)
    assert seen == {"model": "m"}


# ---------------------------------------------------------------- web search (section 9.2 step 4)

from app.research.chat_tools import ANSWER_NOW, CHAT_TOOL_DEFINITIONS, ChatTools, citable_blocks  # noqa: E402
from app.research.lean import default_table  # noqa: E402
from app.research.store import CachingFetcher  # noqa: E402
from tests.test_agent import FakeSafeFetcher, FakeSearch  # noqa: E402

NEWS = "https://coloradosun.com/2026/10/28/amendment-87-poll/"
NEWS_FIRST = "A poll released Oct. 20 found 52 percent of likely voters support Amendment 87."
NEWS_TEXT = NEWS_FIRST + " The tax takes effect in 2027.\n\nThe measure was backed by the state teachers union."


def news_page(url=NEWS, text_=NEWS_TEXT):
    return FetchedPage(
        url=url, final_url=url, domain=url.split("/")[2], content_type="text/html", title="Amendment 87 poll",
        outlet="The Colorado Sun", published_at="2026-10-28", text=text_,
    )


def tool_call(name, tool_id, **tool_input):
    return SimpleNamespace(type="tool_use", id=tool_id, name=name, input=tool_input)


def tool_turn(*calls, before=()):
    """A model turn that writes `before` (text events) and then calls tools."""
    content = [SimpleNamespace(type="thinking", thinking="...", signature="sig"), *calls]
    return [*before, ModelEvent("end", stop_reason="tool_use", usage=USAGE, model="claude-opus-5-5", content=content)]


def cite_result(cited_text, index=0, start=0, end=1):
    return ModelEvent("citation", cited_text=cited_text, search_result_index=index, start_block=start, end_block=end)


SEARCH = tool_call("search_web", "t1", query="Amendment 87 election result", recency="month")
FETCH = tool_call("fetch_page", "t2", url=NEWS, start=None, find=None)
WEB_ANSWER = [
    text("A poll found 52 percent support"), cite_result(NEWS_FIRST), END_BLOCK,
    text("."), END_BLOCK,
    end(),
]


class FakeTurns:
    """One script per model request, in order."""

    def __init__(self, *scripts):
        self.scripts = list(scripts)
        self.calls = []

    async def stream(self, **params):
        self.calls.append({**params, "messages": list(params["messages"])})
        for item in self.scripts[len(self.calls) - 1]:
            if isinstance(item, BaseException):
                raise item
            yield item


def web_agent(store, model, *, pages=None, search=None, **kwargs):
    safe = FakeSafeFetcher(pages=pages if pages is not None else {NEWS: news_page()})
    return ChatAgent(
        model_client=model, store=store, search=search or FakeSearch(), fetcher=CachingFetcher(store, fetcher=safe),
        **kwargs,
    )


def web_client(store, model, **kwargs):
    service, _ = make_service(store)
    app = create_app(
        FakeGeocoder(RESULT), FakeHelper(), research=service, chat_agent_factory=lambda: web_agent(store, model, **kwargs),
        chat_configured=lambda: True,
    )
    return TestClient(app)


def test_request_offers_search_tools_when_search_is_configured(store):
    seed(store)
    model = FakeTurns(ANSWER)
    assert ask(web_client(store, model)).status_code == 200
    params = model.calls[0]
    assert [t["name"] for t in params["tools"]] == ["fetch_page", "search_web"]
    assert params["tools"] is CHAT_TOOL_DEFINITIONS and all(t["strict"] for t in params["tools"])
    assert params["cache_control"] == {"type": "ephemeral"}
    assert params["messages"][0]["content"][-2]["cache_control"] == {"type": "ephemeral"}  # the material


def test_question_the_material_does_not_answer_is_searched_and_the_page_cited(store):
    build_run = seed(store)
    model = FakeTurns(tool_turn(SEARCH), tool_turn(FETCH), WEB_ANSWER)
    evts = events(ask(web_client(store, model), question="What do polls show?"))

    states = [data["state"] for name, data in evts if name == "status"]
    assert states == ["answering", "searching", "answering", "searching", "answering"]
    assert answer_text(evts) == "A poll found 52 percent support [s2]."
    assert evts[-1] == ("done", {})
    sources = evts[-2][1]
    [source] = sources["sources"]
    assert (source["id"], source["url"], source["outlet"], source["kind"]) == ("s2", NEWS, "The Colorado Sun", "news")
    assert source["lean_provenance"].startswith("AllSides") and source["lean_url"].startswith("https://www.allsides.com/")
    # The quote is the cited block as sent, not the API's cited_text.
    quote = NEWS_FIRST + " The tax takes effect in 2027."
    assert sources["citations"] == [{"source_id": "s2", "quote": quote, "verified": True}]
    assert sources["unverified_markers"] == []

    # The search went out as a tool result; the page came back as a citable search result.
    second, third = model.calls[1]["messages"], model.calls[2]["messages"]
    assert second[-2]["content"] is not None and second[-2]["role"] == "assistant"
    [search_result] = second[-1]["content"]
    assert search_result["tool_use_id"] == "t1" and "Sun story" in search_result["content"]
    [page_result] = third[-1]["content"]
    [block] = page_result["content"]  # a tool result with a search_result may hold nothing else
    assert block["type"] == "search_result" and block["source"] == NEWS
    assert block["title"] == (
        "s2: Amendment 87 poll | The Colorado Sun, kind news, lean lean_left, published 2026-10-28 | "
        f"characters 0 to {len(NEWS_TEXT)} of {len(NEWS_TEXT)}, end of page"
    )
    assert block["citations"] == {"enabled": True}
    assert [b["text"] for b in block["content"]] == [
        NEWS_FIRST + " The tax takes effect in 2027.", "The measure was backed by the state teachers union.",
    ]

    # The page is a source of the chat run; the stored result is unchanged.
    [run] = chat_runs(store)
    assert [s.source_id for s in store.sources_for_run(run.run_id)] == ["s1", "s2"]
    assert (run.usage["searches"], run.usage["pages"], run.usage["tool_calls"], run.usage["requests"]) == (1, 1, 2, 3)
    assert store.get_result(CID).run_id == build_run
    assert [s["id"] for s in store.get_result(CID).result["sources"]] == ["s1"]


def test_text_written_before_a_search_is_followed_by_a_paragraph_break(store):
    seed(store)
    model = FakeTurns(tool_turn(SEARCH, before=[text("Let me check."), END_BLOCK]), WEB_ANSWER[-3:])
    evts = events(ask(web_client(store, model)))
    assert answer_text(evts) == "Let me check.\n\n."


def test_citation_of_a_search_result_this_question_did_not_send_is_unverified(store):
    seed(store)
    model = FakeTurns(tool_turn(FETCH), [text("Claim"), cite_result("Made up.", index=3), END_BLOCK, end()])
    evts = events(ask(web_client(store, model)))
    assert answer_text(evts) == "Claim"
    assert evts[-2][1]["citations"] == [{"source_id": None, "quote": "Made up.", "verified": False}]


def test_a_fetched_page_the_build_already_cited_keeps_its_source_id(store):
    seed(store)
    url = "https://leg.colorado.gov/x"  # the seeded build's s1, still in the page cache
    fetch = tool_call("fetch_page", "t2", url=url, start=None, find="graduated")
    answer = [text("It creates a graduated income tax"), cite_result(SENTENCE, start=0, end=2), END_BLOCK, end()]
    model = FakeTurns(tool_turn(fetch), answer)
    evts = events(ask(web_client(store, model, pages={})))
    assert answer_text(evts) == "It creates a graduated income tax [s1]"
    [citation] = evts[-2][1]["citations"]
    assert citation["source_id"] == "s1" and citation["verified"] and SENTENCE in citation["quote"]
    [block] = model.calls[1]["messages"][-1]["content"][0]["content"]
    assert block["title"].startswith("s1: Blue Book | Legislative Council, kind official, lean unrated")
    assert block["title"].endswith(f"find 'graduated': matches at {PAGE_TEXT.lower().find('graduated')}")


def test_an_answer_that_keeps_searching_ends_with_an_error(store):
    seed(store)
    model = FakeTurns(*[tool_turn(SEARCH)] * 3)
    evts = events(ask(web_client(store, model, max_turns=3)))
    assert evts[-1] == ("error", {"code": MODEL_ERROR})
    assert len(model.calls) == 3
    [run] = chat_runs(store)
    assert run.status == "failed" and "no answer after 3 turns" in run.error


def test_failed_fetch_is_a_tool_error_and_the_answer_continues(store):
    seed(store)
    model = FakeTurns(tool_turn(FETCH), [text("I could not find that."), END_BLOCK, end()])
    evts = events(ask(web_client(store, model, pages={})))
    assert evts[-1] == ("done", {})
    [result] = model.calls[1]["messages"][-1]["content"]
    assert result["is_error"] is True and result["content"].startswith("FETCH_ERROR")


# ---------------------------------------------------------------- chat tools


def chat_tools(store, *, pages=None, search=None, budgets=None, clock=None):
    run_id = store.start_run("chat", CID, CHAT_PROMPT_VERSION, "m")
    safe = FakeSafeFetcher(pages=pages if pages is not None else {
        f"https://coloradosun.com/{i}": news_page(f"https://coloradosun.com/{i}") for i in range(6)
    })
    kwargs = {"budgets": budgets} if budgets else {}
    if clock:
        kwargs["clock"] = clock
    return ChatTools(
        store=store, run_id=run_id, contest={"id": CID}, search=search or FakeSearch(),
        fetcher=CachingFetcher(store, fetcher=safe), lean=default_table(), **kwargs,
    )


async def test_chat_tools_allow_three_searches_and_four_pages(store):
    tools = chat_tools(store)
    searches = [await tools.run("search_web", {"query": f"q{i}", "recency": "any"}) for i in range(4)]
    assert [o.is_error for o in searches] == [False, False, False, True]
    assert searches[-1].content == f"BUDGET_EXCEEDED: search budget used up. {ANSWER_NOW}"
    fetches = [await tools.run("fetch_page", {"url": f"https://coloradosun.com/{i}", "start": None, "find": None}) for i in range(5)]
    assert [o.is_error for o in fetches] == [False, False, False, False, True]
    again = await tools.run("fetch_page", {"url": "https://coloradosun.com/0", "start": 10, "find": None})
    assert not again.is_error  # another window of a page already read is free
    assert tools.usage() == {"tool_calls": 8, "searches": 3, "pages": 4}
    assert (await tools.run("fetch_page", {"url": "https://coloradosun.com/1", "start": 0, "find": None})).is_error


async def test_chat_tools_have_only_search_and_fetch(store):
    tools = chat_tools(store)
    for name in ("get_contest", "submit_result", "get_source_lean"):
        outcome = await tools.run(name, {})
        assert outcome.is_error and outcome.content.startswith("UNKNOWN_TOOL")


async def test_chat_tools_time_budget(store):
    now = [0.0]
    tools = chat_tools(store, clock=lambda: now[0])
    now[0] = 61.0
    outcome = await tools.run("search_web", {"query": "q", "recency": "any"})
    assert outcome.is_error and outcome.content.startswith("BUDGET_EXCEEDED: time budget")


async def test_chat_tools_search_error_and_bad_input(store):
    tools = chat_tools(store, search=FakeSearch(error="SEARCH_ERROR"))
    assert (await tools.run("search_web", {"query": "q", "recency": "any"})).content.startswith("SEARCH_ERROR")
    assert (await tools.run("search_web", {"query": "q"})).content.startswith("BAD_INPUT")


async def test_fetch_window_past_the_end_is_an_error(store):
    tools = chat_tools(store)
    outcome = await tools.run("fetch_page", {"url": "https://coloradosun.com/0", "start": 10_000, "find": None})
    assert outcome.is_error and outcome.content.startswith("BAD_INPUT")


async def test_cited_maps_block_ranges_to_the_text_sent(store):
    tools = chat_tools(store)
    await tools.run("fetch_page", {"url": "https://coloradosun.com/0", "start": None, "find": None})
    blocks = tools.results[0].blocks
    assert tools.cited(0, 0, 2) == ("s1", " ".join(blocks))
    assert tools.cited(0, 1, 9) == ("s1", None)
    assert tools.cited(1, 0, 1) == (None, None)


def test_citable_blocks_pack_sentences_within_paragraphs():
    sentence = "This is a sentence of about forty chars."
    text_ = "Heading\n\n" + " ".join([sentence] * 30) + "\n\nLast   paragraph\nwith a line break."
    blocks = citable_blocks(text_, size=200)
    assert blocks[0] == "Heading"
    assert blocks[-1] == "Last paragraph with a line break."
    middle = blocks[1:-1]
    assert all(len(b) <= 200 for b in middle) and " ".join(middle) == " ".join([sentence] * 30)
    assert citable_blocks("x" * 900, size=200) == ["x" * 900]  # one long sentence stays whole
    assert citable_blocks("  \n\n ") == []


def test_window_edges_drop_half_words():
    from app.research.chat_tools import _whole_words

    text_ = "Colorado's income tax rate is flat today."
    assert _whole_words(text_, 3, 30) == "income tax rate is "  # starts mid-word, ends on a word edge
    assert _whole_words(text_, 11, 20) == "income"  # ends mid-word
    assert _whole_words(text_, 0, len(text_)) == text_
    assert _whole_words(text_, 2, 6) == ""


def test_sources_event_uses_the_lean_table_outlet_name():
    # Page metadata gave "Denvergazette" in the 2026-11-29 prebuild; the lean table has the outlet's real name.
    from app.research.chat import CitedPassage
    from app.research.lean import default_table

    result = {"sources": [
        {"id": "s1", "url": "https://www.denvergazette.com/2026/10/02/race/", "outlet": "Denvergazette"},
        {"id": "s2", "url": "https://unlisted.example/a", "outlet": "Unlisted Blog"},
    ]}
    passages = [CitedPassage("s1", "a", True), CitedPassage("s2", "b", True)]
    event = _sources_event(result, passages, {}, default_table())
    assert [s["outlet"] for s in event["sources"]] == ["The Denver Gazette", "Unlisted Blog"]
    assert result["sources"][0]["outlet"] == "Denvergazette"  # the stored result is not changed


def test_no_search_note_only_when_the_chat_has_no_tools():
    from app.research.chat import build_messages

    request = ChatRequest(contest_id=CID, question="Q?")
    contest, result = {"id": CID, "title": "Amendment 87"}, {"sources_before": "2026-11-03"}
    with_search = build_messages(contest, result, [], request, search=True)[0]["content"]
    without = build_messages(contest, result, [], request, search=False)[0]["content"]
    assert NO_SEARCH_NOTE not in [b.get("text") for b in with_search]
    assert without[:-1] == [*with_search[:-1], {"type": "text", "text": NO_SEARCH_NOTE}]
