import asyncio
import copy
import json
from types import SimpleNamespace

import pytest

from app.research import agent as agent_module
from app.research.agent import (
    BUDGET_GAP,
    MODEL_ERROR,
    MODEL_REFUSED,
    RESEARCH_FAILED,
    AnthropicModel,
    ResearchAgent,
    ResearchError,
)
from app.research.fetch import FetchedPage, FetchError
from app.research.models import ResearchDraft, ResearchResult
from app.research.prompts import BUILD_SYSTEM, NUDGE_SUBMIT, PROMPT_VERSION
from app.research.search import SearchError, SearchResult
from app.research.store import CachingFetcher, ResearchStore
from app.research.tools import TOOL_DEFINITIONS, Budgets
from app.research.verify import UNVERIFIED_GAP, survey_topic_ids

CONTEST = {
    "id": "co-2026-amendment-99",
    "type": "measure",
    "title": "Amendment 99: Test Sales Tax",
    "official_urls": ["https://leg.colorado.gov/bluebook"],
}
PAT = "co-2026-us-senate--pat-example"
LEE = "co-2026-us-senate--lee-sample"
CANDIDATE_CONTEST = {
    "id": "co-2026-us-senate", "type": "candidate", "title": "US Senate", "official_urls": [],
    "candidates": [{"id": PAT, "name": "Pat Example", "party": "Independent"},
                   {"id": LEE, "name": "Lee Sample", "party": "Unaffiliated"}],
}

BLUE_BOOK = "https://leg.colorado.gov/bluebook"
SUN = "https://coloradosun.com/2026/10/01/amendment-99/"
EXAMINER = "https://www.washingtonexaminer.com/news/amendment-99"

TEXTS = {
    BLUE_BOOK: "Amendment 99 would raise the state sales tax rate from 2.9 percent to 3.4 percent beginning in 2027. "
    "The measure is expected to increase state revenue by $410 million in its first full year.",
    SUN: "Supporters say the money would pay for rural school buses and teacher salaries across the state.",
    EXAMINER: "Opponents argue the increase would hit low-income families hardest at the checkout counter.",
}

Q_RATE = "raise the state sales tax rate from 2.9 percent to 3.4 percent"
Q_REVENUE = "increase state revenue by $410 million in its first full year"
Q_FOR = "pay for rural school buses and teacher salaries"
Q_AGAINST = "hit low-income families hardest at the checkout counter"


# ---------------------------------------------------------------- fakes


def page(url: str) -> FetchedPage:
    return FetchedPage(
        url=url, final_url=url, domain=url.split("/")[2], content_type="text/html", title=f"Title of {url}",
        outlet=url.split("/")[2], published_at="2026-10-01", text=TEXTS[url], retrieved_at="2026-11-13T00:00:00+00:00",
    )


class FakeSafeFetcher:
    def __init__(self, pages=None, failures=None):
        self.pages = pages if pages is not None else {url: page(url) for url in TEXTS}
        self.failures = failures or {}
        self.calls = []

    async def fetch(self, url):
        self.calls.append(url)
        if url in self.failures:
            raise FetchError(self.failures[url], "blocked for the test")
        if url not in self.pages:
            raise FetchError("FETCH_ERROR", "HTTP 404")
        return self.pages[url]


class FakeSearch:
    name = "fake"

    def __init__(self, error=None):
        self.error = error
        self.queries = []

    async def search(self, query, recency="any", before=None):
        self.queries.append((query, recency))
        if self.error:
            raise SearchError(self.error)
        return [
            SearchResult("Sun story", SUN, "coloradosun.com", "snippet", "2026-10-01"),
            SearchResult("Examiner story", EXAMINER, "washingtonexaminer.com", "snippet", None),
        ]


def tool(name, tool_id, **tool_input):
    return SimpleNamespace(type="tool_use", id=tool_id, name=name, input=tool_input)


def text(value="Thinking out loud."):
    return SimpleNamespace(type="text", text=value)


def usage(input_tokens=1000, output_tokens=200, read=0, write=0):
    return SimpleNamespace(
        input_tokens=input_tokens, output_tokens=output_tokens,
        cache_read_input_tokens=read, cache_creation_input_tokens=write,
    )


def reply(*blocks, stop_reason=None, model="claude-opus-5-5", stop_details=None):
    if stop_reason is None:
        stop_reason = "tool_use" if any(b.type == "tool_use" for b in blocks) else "end_turn"
    return SimpleNamespace(content=list(blocks), stop_reason=stop_reason, usage=usage(), model=model, stop_details=stop_details)


class FakeModel:
    """Scripted model. Each step is a response, or a function of the request messages returning one."""

    def __init__(self, steps):
        self.steps = list(steps)
        self.requests = []

    async def create(self, **params):
        self.requests.append({**params, "messages": copy.deepcopy(params["messages"])})
        if not self.steps:
            raise AssertionError("model called more times than scripted")
        step = self.steps.pop(0)
        return step(params["messages"]) if callable(step) else step


def last_results(messages) -> list[dict]:
    return messages[-1]["content"]


def bio_claim(cid, text_, *cites):
    """A candidate claim (bio or position): no topic_ids of its own."""
    return {"id": cid, "text": text_, "citations": [{"source_id": s, "quote": q} for s, q in cites]}


def claim(cid, text_, *cites, topics=()):
    """A measure claim."""
    return {**bio_claim(cid, text_, *cites), "topic_ids": list(topics)}


def measure_draft(**overrides):
    measure = {
        "number": "Amendment 99",
        "title": "Test Sales Tax",
        "summary": [claim("c1", "It raises the sales tax rate to 3.4 percent.", ("s1", Q_RATE))],
        "yes_effect": [],
        "no_effect": [],
        "fiscal_impact": [claim("c2", "It raises $410 million in the first year.", ("s1", Q_REVENUE))],
        "supporters": [],
        "opponents": [],
        "arguments_for": [claim("c3", "Supporters say it funds schools.", ("s2", Q_FOR))],
        "arguments_against": [claim("c4", "Opponents say it hurts low-income families.", ("s3", Q_AGAINST))],
        "topic_ids": ["taxes_spending", "education"],
        "full_text_url": BLUE_BOOK,
    }
    draft = {
        "contest_type": "measure",
        "candidate": None,
        "measure": measure,
        "gaps": [],
        "conflicts": [],
        "outcome": None,
        "source_kinds": [
            {"source_id": "s1", "kind": "news"},  # wrong on purpose: the lean table says official
            {"source_id": "s2", "kind": "news"},
            {"source_id": "s3", "kind": "news"},
        ],
    }
    for key, value in overrides.items():
        if key in measure:
            measure[key] = value
        else:
            draft[key] = value
    return draft


RESEARCH_TURNS = [
    reply(tool("get_contest", "t1", contest_id=CONTEST["id"])),
    reply(tool("search_web", "t2", query="Amendment 99 Colorado", recency="year")),
    reply(tool("fetch_page", "t3", url=BLUE_BOOK, start=None, find="Amendment 99")),
    reply(tool("fetch_page", "t4", url=SUN, start=None, find=None)),
    reply(tool("fetch_page", "t5", url=EXAMINER, start=None, find=None)),
]


def submit(draft, tool_id="t9"):
    return reply(text("Submitting."), tool("submit_result", tool_id, **draft))


@pytest.fixture
def store(tmp_path):
    return ResearchStore(tmp_path / "research.db")


def make_agent(store, steps, *, search=None, safe=None, budgets=Budgets(), **kwargs):
    model = FakeModel(steps)
    agent = ResearchAgent(
        model_client=model,
        store=store,
        search=search or FakeSearch(),
        fetcher=CachingFetcher(store, safe or FakeSafeFetcher()),
        budgets=budgets,
        now=lambda: "2026-11-13T12:00:00+00:00",
        **kwargs,
    )
    return agent, model


# ---------------------------------------------------------------- the happy path


async def test_build_stores_verified_result(store):
    agent, model = make_agent(store, [*RESEARCH_TURNS, submit(measure_draft())])
    outcome = await agent.build(CONTEST)
    result = outcome.result

    ResearchResult.model_validate(result)
    assert result["contest_id"] == CONTEST["id"]
    assert result["contest_type"] == "measure"
    assert result["prompt_version"] == PROMPT_VERSION
    assert result["model"] == "claude-opus-5-5"
    assert result["built_at"] == "2026-11-13T12:00:00+00:00"
    assert [c["id"] for c in result["measure"]["summary"]] == ["c1"]
    assert all(c["verified"] for c in result["measure"]["summary"][0]["citations"])
    assert outcome.report.total_claims == outcome.report.kept_claims == 4

    stored = store.get_result(CONTEST["id"])
    assert stored.result == result and stored.run_id == outcome.run_id
    assert store.get_fresh_result(CONTEST["id"], PROMPT_VERSION) is not None
    run = store.get_run(outcome.run_id)
    assert run.status == "succeeded"
    assert run.tool_calls == 5
    assert run.usage["requests"] == 6
    assert run.usage["input_tokens"] == 6000 and run.usage["output_tokens"] == 1200
    assert run.usage["searches"] == 1 and run.usage["pages"] == 3
    assert run.cost_usd == pytest.approx((6000 * 4 + 1200 * 20) / 1e6)
    assert run.dropped == []
    assert len(model.requests) == 6


async def test_sources_carry_table_kind_lean_and_attribution_link(store):
    agent, _ = make_agent(store, [*RESEARCH_TURNS, submit(measure_draft())])
    result = (await agent.build(CONTEST)).result
    by_id = {s["id"]: s for s in result["sources"]}
    assert list(by_id) == ["s1", "s2", "s3"]
    assert (by_id["s1"]["kind"], by_id["s1"]["lean"], by_id["s1"]["lean_provenance"]) == ("official", "unrated", "none")
    assert (by_id["s2"]["kind"], by_id["s2"]["lean"]) == ("news", "lean_left")
    assert by_id["s2"]["lean_url"].startswith("https://www.allsides.com/news-source/")
    assert by_id["s2"]["lean_provenance"].startswith("AllSides, checked ")
    assert (by_id["s3"]["kind"], by_id["s3"]["lean"]) == ("news", "lean_right")
    assert by_id["s1"]["url"] == BLUE_BOOK and by_id["s1"]["retrieved_at"] == "2026-11-13T00:00:00+00:00"
    assert result["balance"] == {"left": 1, "center": 0, "right": 1, "unrated": 0, "balanced": True, "note": None}


async def test_requests_keep_a_stable_cacheable_prefix(store):
    agent, model = make_agent(store, [*RESEARCH_TURNS, submit(measure_draft())])
    await agent.build(CONTEST)
    first = model.requests[0]
    assert first["system"] == BUILD_SYSTEM
    assert first["tools"] is TOOL_DEFINITIONS
    assert first["thinking"] == {"type": "adaptive"}
    assert first["output_config"] == {"effort": "high"}
    assert first["cache_control"] == {"type": "ephemeral"}
    assert first["fallbacks"] == "default" and first["betas"] == ["server-side-fallback-2026-07-01"]
    assert "tool_choice" not in first
    for earlier, later in zip(model.requests, model.requests[1:]):
        assert {k: v for k, v in earlier.items() if k != "messages"} == {k: v for k, v in later.items() if k != "messages"}
        assert later["messages"][: len(earlier["messages"])] == earlier["messages"]
    assert CONTEST["id"] not in json.dumps(first["tools"]) + first["system"]
    assert first["messages"] == [{"role": "user", "content": (
        f"Research contest {CONTEST['id']}. Research date: November 2, 2026, before election day. "
        "Use only sources published before November 3, 2026."
    )}]


async def test_tool_results_reach_the_model(store):
    agent, model = make_agent(store, [*RESEARCH_TURNS, submit(measure_draft())])
    await agent.build(CONTEST)
    contest_result = last_results(model.requests[1]["messages"])[0]
    assert contest_result["tool_use_id"] == "t1" and json.loads(contest_result["content"])["id"] == CONTEST["id"]
    search_result = json.loads(last_results(model.requests[2]["messages"])[0]["content"])
    assert [(r["domain"], r["lean"]) for r in search_result["results"]] == [
        ("coloradosun.com", "lean_left"), ("washingtonexaminer.com", "lean_right")]
    fetched = json.loads(last_results(model.requests[3]["messages"])[0]["content"])
    assert fetched["source_id"] == "s1" and fetched["kind"] == "official"
    assert fetched["find"]["matches"] == [0]


# ---------------------------------------------------------------- turn handling


async def test_parallel_tool_calls_answered_in_one_message_in_order(store):
    steps = [
        reply(tool("fetch_page", "a", url=BLUE_BOOK, start=None, find=None),
              tool("get_source_lean", "b", url_or_domain="denverpost.com"),
              tool("fetch_page", "c", url="https://missing.example/x", start=None, find=None)),
        lambda messages: submit(measure_draft(arguments_for=[], arguments_against=[])),
    ]
    agent, model = make_agent(store, steps)
    await agent.build(CONTEST)
    results = last_results(model.requests[1]["messages"])
    assert [r["tool_use_id"] for r in results] == ["a", "b", "c"]
    assert "is_error" not in results[0] and "is_error" not in results[1]
    assert results[2]["is_error"] is True and results[2]["content"].startswith("FETCH_ERROR")


async def test_end_turn_without_submit_gets_a_nudge(store):
    steps = [*RESEARCH_TURNS, reply(text("I am done.")), submit(measure_draft())]
    agent, model = make_agent(store, steps)
    await agent.build(CONTEST)
    assert model.requests[-1]["messages"][-2]["role"] == "assistant"
    assert model.requests[-1]["messages"][-1] == {"role": "user", "content": NUDGE_SUBMIT}


async def test_too_many_nudges_fail_the_build(store):
    steps = [*RESEARCH_TURNS, reply(text()), reply(text()), reply(text())]
    agent, _ = make_agent(store, steps)
    with pytest.raises(ResearchError) as err:
        await agent.build(CONTEST)
    assert err.value.code == RESEARCH_FAILED


async def test_pause_turn_continues_without_tool_results(store):
    steps = [*RESEARCH_TURNS, reply(text("..."), stop_reason="pause_turn"), submit(measure_draft())]
    agent, model = make_agent(store, steps)
    await agent.build(CONTEST)
    assert model.requests[-1]["messages"][-1]["role"] == "assistant"


async def test_refusal_fails_with_category_and_logs_run(store):
    steps = [reply(text(), stop_reason="refusal", stop_details=SimpleNamespace(category="cyber"))]
    agent, _ = make_agent(store, steps)
    with pytest.raises(ResearchError) as err:
        await agent.build(CONTEST)
    assert (err.value.code, err.value.detail) == (MODEL_REFUSED, "cyber")
    runs = store_runs(store)
    assert runs[0].status == "failed" and runs[0].error == "MODEL_REFUSED: cyber"
    assert store.get_result(CONTEST["id"]) is None


async def test_max_tokens_fails(store):
    agent, _ = make_agent(store, [reply(text(), stop_reason="max_tokens")])
    with pytest.raises(ResearchError) as err:
        await agent.build(CONTEST)
    assert err.value.code == MODEL_ERROR


async def test_model_client_error_fails_and_logs(store):
    class Broken:
        async def create(self, **params):
            raise ResearchError(MODEL_ERROR, "APIConnectionError")

    agent = ResearchAgent(model_client=Broken(), store=store, search=FakeSearch(),
                          fetcher=CachingFetcher(store, FakeSafeFetcher()))
    with pytest.raises(ResearchError):
        await agent.build(CONTEST)
    assert store_runs(store)[0].error == "MODEL_ERROR: APIConnectionError"


async def test_unexpected_exception_marks_run_failed(store):
    class Crashing:
        async def create(self, **params):
            raise RuntimeError("boom")

    agent = ResearchAgent(model_client=Crashing(), store=store, search=FakeSearch(),
                          fetcher=CachingFetcher(store, FakeSafeFetcher()))
    with pytest.raises(RuntimeError):
        await agent.build(CONTEST)
    assert store_runs(store)[0].status == "failed" and store_runs(store)[0].error == "INTERNAL_ERROR"


async def test_turn_limit(store):
    steps = [reply(tool("get_source_lean", f"t{i}", url_or_domain="x.com")) for i in range(3)]
    agent, _ = make_agent(store, steps, max_turns=3)
    with pytest.raises(ResearchError, match="no result after 3 turns"):
        await agent.build(CONTEST)


async def test_hard_timeout(store):
    class Slow:
        async def create(self, **params):
            await asyncio.sleep(1)

    agent = ResearchAgent(model_client=Slow(), store=store, search=FakeSearch(),
                          fetcher=CachingFetcher(store, FakeSafeFetcher()), hard_timeout=0.01)
    with pytest.raises(ResearchError, match="timed out"):
        await agent.build(CONTEST)
    assert store_runs(store)[0].status == "failed"


async def test_fallback_model_is_recorded(store):
    steps = [*RESEARCH_TURNS, reply(text(), tool("submit_result", "t9", **measure_draft()), model="claude-opus-5")]
    agent, _ = make_agent(store, steps)
    outcome = await agent.build(CONTEST)
    assert outcome.result["model"] == "claude-opus-5"
    assert store.get_result(CONTEST["id"]).model == "claude-opus-5"
    assert store.get_run(outcome.run_id).usage["served_by"] == "claude-opus-5"


# ---------------------------------------------------------------- submissions


async def test_schema_invalid_submission_gets_feedback(store):
    bad = measure_draft()
    del bad["source_kinds"]
    steps = [*RESEARCH_TURNS, submit(bad, "t8"), submit(measure_draft())]
    agent, model = make_agent(store, steps)
    await agent.build(CONTEST)
    feedback = last_results(model.requests[-1]["messages"])[0]
    assert feedback["tool_use_id"] == "t8" and feedback["is_error"] is True
    assert "source_kinds" in feedback["content"]


async def test_three_invalid_submissions_fail(store):
    bad = {"contest_type": "measure"}
    steps = [*RESEARCH_TURNS, submit(bad), submit(bad), submit(bad)]
    agent, _ = make_agent(store, steps)
    with pytest.raises(ResearchError, match="did not match the schema"):
        await agent.build(CONTEST)


@pytest.mark.parametrize(
    "overrides",
    [
        {"contest_type": "candidate"},
        {"measure": None},
        {"candidate": {"office": "US Senate", "candidates": []}},
    ],
)
async def test_contest_type_must_match_the_record(store, overrides):
    steps = [*RESEARCH_TURNS, submit(measure_draft(**overrides), "t8"), submit(measure_draft())]
    agent, model = make_agent(store, steps)
    await agent.build(CONTEST)
    feedback = last_results(model.requests[-1]["messages"])[0]
    assert feedback["is_error"] is True and "measure contest" in feedback["content"]


async def test_duplicate_claim_ids_get_feedback(store):
    dup = measure_draft(fiscal_impact=[claim("c1", "It raises $410 million in the first year.", ("s1", Q_REVENUE))])
    steps = [*RESEARCH_TURNS, submit(dup, "t8"), submit(measure_draft())]
    agent, model = make_agent(store, steps)
    await agent.build(CONTEST)
    feedback = last_results(model.requests[-1]["messages"])[0]
    assert feedback["is_error"] is True and "repeated: c1." in feedback["content"]


async def test_other_calls_in_the_submit_turn_are_not_run(store):
    bad = measure_draft(contest_type="candidate")
    steps = [*RESEARCH_TURNS,
             reply(tool("search_web", "x1", query="more", recency="any"), tool("submit_result", "x2", **bad)),
             submit(measure_draft())]
    search = FakeSearch()
    agent, model = make_agent(store, steps, search=search)
    await agent.build(CONTEST)
    results = last_results(model.requests[-1]["messages"])
    assert [r["tool_use_id"] for r in results] == ["x1", "x2"]
    assert results[0]["content"].startswith("Not run")
    assert len(search.queries) == 1


async def test_bad_quotes_get_one_retry_with_the_failures(store):
    bad = measure_draft(
        summary=[claim("c1", "x", ("s1", "raise the state sales tax rate from 2.9 percent to 3.9 percent"))],
        fiscal_impact=[claim("c2", "y", ("s7", Q_REVENUE))],
    )
    steps = [*RESEARCH_TURNS, submit(bad, "t8"), submit(measure_draft())]
    agent, model = make_agent(store, steps)
    outcome = await agent.build(CONTEST)
    feedback = last_results(model.requests[-1]["messages"])[0]
    assert feedback["is_error"] is True
    assert "2 of 4 claims" in feedback["content"]
    assert "claim c1, source s1: QUOTE_NOT_FOUND" in feedback["content"]
    assert "claim c2, source s7: UNKNOWN_SOURCE" in feedback["content"]
    assert outcome.report.dropped == []
    assert UNVERIFIED_GAP not in json.dumps(outcome.result["gaps"])


async def test_a_few_bad_quotes_are_dropped_without_retry(store):
    draft = measure_draft(yes_effect=[claim("c5", "made up", ("s1", "this sentence is not in the blue book at all"))])
    agent, model = make_agent(store, [*RESEARCH_TURNS, submit(draft)])
    outcome = await agent.build(CONTEST)
    assert outcome.result["measure"]["yes_effect"] == []
    assert [d.claim_id for d in outcome.report.dropped] == ["c5"]
    assert store.get_run(outcome.run_id).dropped[0]["claim_id"] == "c5"
    assert len(model.requests) == len(RESEARCH_TURNS) + 1


async def test_still_failing_after_retry_keeps_what_verified_with_a_gap(store):
    bad = measure_draft(
        summary=[claim("c1", "x", ("s1", "a quote that does not appear anywhere"))],
        fiscal_impact=[claim("c2", "y", ("s1", "another quote that does not appear"))],
    )
    agent, _ = make_agent(store, [*RESEARCH_TURNS, submit(bad), submit(bad)])
    outcome = await agent.build(CONTEST)
    assert outcome.result["measure"]["summary"] == [] and len(outcome.result["measure"]["arguments_for"]) == 1
    assert any(g["about"] == UNVERIFIED_GAP for g in outcome.result["gaps"])
    assert {d["claim_id"] for d in store.get_run(outcome.run_id).dropped} == {"c1", "c2"}


async def test_nothing_verified_after_retry_fails(store):
    nothing = measure_draft(summary=[], fiscal_impact=[], arguments_for=[], arguments_against=[])
    agent, _ = make_agent(store, [*RESEARCH_TURNS, submit(nothing), submit(nothing)])
    with pytest.raises(ResearchError, match="no claim could be verified"):
        await agent.build(CONTEST)
    assert store.get_result(CONTEST["id"]) is None


async def test_submit_without_any_fetched_page_fails(store):
    agent, _ = make_agent(store, [submit(measure_draft())])
    with pytest.raises(ResearchError, match="no page was fetched"):
        await agent.build(CONTEST)


async def test_invalid_topic_ids_and_conflicts_pruned(store):
    draft = measure_draft(topic_ids=["taxes_spending", "made_up_topic"],
                          conflicts=[{"about": "revenue", "claim_ids": ["c2", "c99"]}])
    agent, _ = make_agent(store, [*RESEARCH_TURNS, submit(draft)])
    outcome = await agent.build(CONTEST)
    assert outcome.result["measure"]["topic_ids"] == ["taxes_spending"]
    assert outcome.result["conflicts"] == []


async def test_only_cited_sources_are_listed(store):
    draft = measure_draft(arguments_against=[])
    agent, _ = make_agent(store, [*RESEARCH_TURNS, submit(draft)])
    result = (await agent.build(CONTEST)).result
    assert [s["id"] for s in result["sources"]] == ["s1", "s2"]
    assert result["balance"]["balanced"] is False and result["balance"]["note"]


def person(candidate_id, name="Pat Example", **overrides):
    return {"candidate_id": candidate_id, "name": name, "party": "Independent", "incumbent": False, "website": None,
            "bio": [], "positions": [], "news": [], **overrides}


def candidate_draft(*people):
    return {"contest_type": "candidate", "candidate": {"office": "US Senate", "candidates": list(people)},
            "measure": None, "gaps": [], "conflicts": [], "outcome": None, "source_kinds": []}


async def test_candidate_news_ids_filtered_and_listed(store):
    pat = person(
        PAT,
        bio=[bio_claim("c1", "Background.", ("s2", Q_FOR)), bio_claim("c4", "More.", ("s3", Q_AGAINST))],
        positions=[{"issue_label": "Taxes", "topic_ids": ["taxes_spending", "nope"],
                    "claims": [bio_claim("c2", "Position.", ("s1", Q_RATE))]},
                   {"issue_label": "Guns", "topic_ids": ["guns"],
                    "claims": [bio_claim("c3", "Dropped.", ("s1", "not a quote from the blue book text"))]}],
        news=["s3", "s3", "s42"],
    )
    agent, _ = make_agent(store, [*RESEARCH_TURNS, submit(candidate_draft(pat, person(LEE, "Lee Sample")))])
    result = (await agent.build(CANDIDATE_CONTEST)).result
    first = result["candidate"]["candidates"][0]
    assert first["news"] == ["s3"]
    assert [p["issue_label"] for p in first["positions"]] == ["Taxes"]
    assert first["positions"][0]["topic_ids"] == ["taxes_spending"]
    assert [s["id"] for s in result["sources"]] == ["s1", "s2", "s3"]


async def test_candidate_news_urls_map_to_source_ids(store):
    # The model may list URLs instead of IDs (live build, 2026-11-28): each URL maps to the page it fetched.
    pat = person(PAT, bio=[bio_claim("c1", "Background.", ("s2", Q_FOR))],
                 news=["http://washingtonexaminer.com/news/amendment-99/", "[s2]", SUN, "The Colorado Sun", "s9"])
    agent, _ = make_agent(store, [*RESEARCH_TURNS, submit(candidate_draft(pat, person(LEE, "Lee Sample")))])
    outcome = await agent.build(CANDIDATE_CONTEST)
    assert outcome.result["candidate"]["candidates"][0]["news"] == ["s3", "s2"]
    assert [s["id"] for s in outcome.result["sources"]] == ["s2", "s3"]
    run = store.get_run(outcome.run_id)
    assert run.usage["news_unmatched"] == ["The Colorado Sun", "s9"]


def test_news_prompt_and_schema_ask_for_source_ids():
    assert "`news` holds source IDs" in BUILD_SYSTEM
    news = ResearchDraft.model_json_schema()["$defs"]["DraftCandidate"]["properties"]["news"]
    assert "Source IDs" in news["description"]


async def test_candidates_follow_the_contest_record(store):
    # submitted out of order with a misspelled name and another party: the record wins on all three
    lee = person(LEE, "Lee Sampel", party="Green", bio=[bio_claim("c1", "Background.", ("s2", Q_FOR))])
    pat = person(PAT, "Pat Example", party=None, bio=[bio_claim("c2", "More.", ("s3", Q_AGAINST))])
    agent, _ = make_agent(store, [*RESEARCH_TURNS, submit(candidate_draft(lee, pat))])
    result = (await agent.build(CANDIDATE_CONTEST)).result
    people = result["candidate"]["candidates"]
    assert [(p["candidate_id"], p["name"], p["party"]) for p in people] == [
        (PAT, "Pat Example", "Independent"), (LEE, "Lee Sample", "Unaffiliated")]
    assert people[1]["bio"][0]["id"] == "c1"


async def test_record_without_party_keeps_the_model_party(store):
    contest = {**CANDIDATE_CONTEST, "candidates": [{"id": PAT, "name": "Pat Example", "party": None}]}
    draft = candidate_draft(person(PAT, party="Independent", bio=[bio_claim("c1", "Background.", ("s2", Q_FOR))]))
    agent, _ = make_agent(store, [*RESEARCH_TURNS, submit(draft)])
    result = (await agent.build(contest)).result
    assert result["candidate"]["candidates"][0]["party"] == "Independent"


@pytest.mark.parametrize(
    "people, expected",
    [
        ([PAT], f"missing candidates: {LEE}"),
        ([PAT, LEE, "co-2026-us-senate--someone-else"], "unknown candidate_id: co-2026-us-senate--someone-else"),
        ([PAT, PAT, LEE], f"repeated candidate_id: {PAT}"),
    ],
)
async def test_candidate_ids_must_match_the_record(store, people, expected):
    bio = [bio_claim("c1", "Background.", ("s2", Q_FOR))]
    bad = candidate_draft(*(person(cid, bio=[bio_claim(f"b{i}", "Background.", ("s2", Q_FOR))]) for i, cid in enumerate(people)))
    good = candidate_draft(person(PAT, bio=bio), person(LEE, "Lee Sample"))
    steps = [*RESEARCH_TURNS, submit(bad, "t8"), submit(good)]
    agent, model = make_agent(store, steps)
    await agent.build(CANDIDATE_CONTEST)
    feedback = last_results(model.requests[-1]["messages"])[0]
    assert feedback["is_error"] is True and expected in feedback["content"]
    assert f"{LEE} (Lee Sample)" in feedback["content"]


async def test_candidate_contest_without_candidates_fails(store):
    agent, model = make_agent(store, [])
    with pytest.raises(ResearchError, match="lists no candidates"):
        await agent.build({**CANDIDATE_CONTEST, "candidates": []})
    assert model.requests == []
    assert store_runs(store)[0].status == "failed"


async def test_measure_claim_topics_filtered_and_added_to_the_measure(store):
    draft = measure_draft(
        topic_ids=["taxes_spending"],
        summary=[claim("c1", "It raises the sales tax rate to 3.4 percent.", ("s1", Q_RATE), topics=["taxes_spending", "nope"])],
        arguments_for=[claim("c3", "Supporters say it funds schools.", ("s2", Q_FOR), topics=["education"])],
        arguments_against=[claim("c4", "Opponents say it hurts low-income families.", ("s3", Q_AGAINST))],
        supporters=[{"name": "Yes on 99", "kind": "issue_committee",
                     "claims": [claim("c5", "The committee backs it.", ("s2", Q_FOR), topics=["business_labor"])]}],
        opponents=[{"name": "Dropped", "kind": "organization",
                    "claims": [claim("c6", "Unverified.", ("s3", "not in the page text at all, anywhere"), topics=["guns"])]}],
    )
    agent, _ = make_agent(store, [*RESEARCH_TURNS, submit(draft)])
    measure = (await agent.build(CONTEST)).result["measure"]
    assert measure["summary"][0]["topic_ids"] == ["taxes_spending"]
    assert measure["arguments_against"][0]["topic_ids"] == []
    assert measure["supporters"][0]["claims"][0]["topic_ids"] == ["business_labor"]
    # claim topics join the measure's list, in order; a dropped claim's topics do not
    assert measure["topic_ids"] == ["taxes_spending", "education", "business_labor"]


async def test_measure_claim_without_topic_ids_is_invalid(store):
    bad = measure_draft(summary=[bio_claim("c1", "It raises the sales tax rate to 3.4 percent.", ("s1", Q_RATE))])
    steps = [*RESEARCH_TURNS, submit(bad, "t8"), submit(measure_draft())]
    agent, model = make_agent(store, steps)
    await agent.build(CONTEST)
    feedback = last_results(model.requests[-1]["messages"])[0]
    assert feedback["is_error"] is True and "topic_ids" in feedback["content"]


async def test_model_kind_used_only_for_domains_not_in_the_table(store):
    other = "https://committee.example/why-yes"
    TEXTS_EXTRA = "Vote yes on Amendment 99 to give every rural school a reliable bus route."
    safe = FakeSafeFetcher()
    safe.pages[other] = FetchedPage(url=other, final_url=other, domain="committee.example", content_type="text/html",
                                    title="Yes", outlet="Yes Committee", published_at=None, text=TEXTS_EXTRA)
    draft = measure_draft(arguments_for=[claim("c3", "The committee says...", ("s4", "give every rural school a reliable bus route"))])
    draft["source_kinds"].append({"source_id": "s4", "kind": "campaign"})
    steps = [*RESEARCH_TURNS, reply(tool("fetch_page", "t6", url=other, start=None, find=None)), submit(draft)]
    agent, _ = make_agent(store, steps, safe=safe)
    result = (await agent.build(CONTEST)).result
    s4 = next(s for s in result["sources"] if s["id"] == "s4")
    assert (s4["kind"], s4["lean"]) == ("campaign", "unrated")


# ---------------------------------------------------------------- budgets


async def test_search_budget_returns_error_and_records_gap(store):
    steps = [
        reply(tool("search_web", "s1", query="one", recency="any")),
        reply(tool("search_web", "s2", query="two", recency="any")),
        *RESEARCH_TURNS[2:],
        submit(measure_draft()),
    ]
    search = FakeSearch()
    agent, model = make_agent(store, steps, search=search, budgets=Budgets(searches=1))
    result = (await agent.build(CONTEST)).result
    over = last_results(model.requests[2]["messages"])[0]
    assert over["is_error"] is True and over["content"].startswith("BUDGET_EXCEEDED: search budget")
    assert "Continue with the other tools" in over["content"]
    assert len(search.queries) == 1
    assert {"about": BUDGET_GAP, "searched_for": "search budget"} in result["gaps"]


async def test_model_that_ignores_the_tool_call_budget_fails(store):
    steps = [reply(tool("get_source_lean", f"s{i}", url_or_domain="x.com")) for i in range(5)]
    agent, model = make_agent(store, steps, budgets=Budgets(tool_calls=1))
    with pytest.raises(ResearchError, match="after the budget"):
        await agent.build(CONTEST)
    assert len(model.requests) == 5
    assert "call submit_result now" in last_results(model.requests[2]["messages"])[0]["content"]


async def test_rereading_a_page_does_not_use_page_budget(store):
    steps = [
        *RESEARCH_TURNS[2:4],
        reply(tool("fetch_page", "again", url=SUN, start=10, find=None)),
        reply(tool("fetch_page", "third", url=EXAMINER, start=None, find=None)),
        submit(measure_draft()),
    ]
    safe = FakeSafeFetcher()
    agent, model = make_agent(store, steps, safe=safe, budgets=Budgets(pages=2))
    result = (await agent.build(CONTEST)).result
    again = json.loads(last_results(model.requests[3]["messages"])[0]["content"])
    assert again["source_id"] == "s2" and again["start"] == 10
    assert safe.calls == [BLUE_BOOK, SUN]
    third = last_results(model.requests[4]["messages"])[0]
    assert third["content"].startswith("BUDGET_EXCEEDED: page budget")
    assert result["measure"]["arguments_against"] == []


async def test_time_budget(store):
    ticks = iter([0.0, 0.0, 500.0, 500.0, 500.0])
    steps = [reply(tool("get_contest", "a", contest_id=CONTEST["id"])),
             reply(tool("get_contest", "b", contest_id=CONTEST["id"])),
             reply(text()), reply(text()), reply(text())]
    agent, model = make_agent(store, steps, clock=lambda: next(ticks), budgets=Budgets(seconds=240))
    with pytest.raises(ResearchError):
        await agent.build(CONTEST)
    assert last_results(model.requests[2]["messages"])[0]["content"].startswith("BUDGET_EXCEEDED: time budget")


# ---------------------------------------------------------------- prompt and client


def test_prompt_topic_list_matches_the_survey():
    for topic_id in survey_topic_ids():
        assert topic_id in BUILD_SYSTEM
    listed = BUILD_SYSTEM.split("when they fit, and leave the list empty when none fit: ")[1].split(".")[0]
    assert [t.strip() for t in listed.replace("\n", " ").split(",")] == survey_topic_ids()


def test_cost_uses_cache_prices():
    usage_ = agent_module.Usage()
    usage_.add(usage(input_tokens=1_000_000, output_tokens=100_000, read=2_000_000, write=1_000_000))
    assert usage_.cost("claude-opus-5-5") == pytest.approx(4 + 2 + 0.4 + 5)
    assert usage_.cost("some-other-model") is None


async def test_anthropic_model_streams_and_returns_final_message():
    final = object()
    seen = {}

    class Stream:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc):
            return False

        async def get_final_message(self):
            return final

    class Messages:
        def stream(self, **params):
            seen.update(params)
            return Stream()

    client = SimpleNamespace(beta=SimpleNamespace(messages=Messages()))
    assert await AnthropicModel(client).create(model="m", messages=[]) is final
    assert seen == {"model": "m", "messages": []}


async def test_anthropic_model_keeps_the_api_error_message():
    import anthropic
    import httpx2

    request = httpx2.Request("POST", "https://api.anthropic.com/v1/messages")
    response = httpx2.Response(400, request=request)
    body = {"type": "error", "error": {"type": "invalid_request_error", "message": "The compiled grammar is too large"}}
    error = anthropic.BadRequestError("Error code: 400", response=response, body=body)

    class Messages:
        def stream(self, **params):
            raise error

    client = SimpleNamespace(beta=SimpleNamespace(messages=Messages()))
    with pytest.raises(ResearchError) as err:
        await AnthropicModel(client).create(model="m", messages=[])
    assert (err.value.code, err.value.detail) == (MODEL_ERROR, "HTTP 400: The compiled grammar is too large")


def store_runs(store):
    with store._conn() as conn:
        ids = [row["run_id"] for row in conn.execute("SELECT run_id FROM runs ORDER BY started_at")]
    return [store.get_run(run_id) for run_id in ids]


def test_source_record_prefers_the_lean_table_outlet_name():
    from types import SimpleNamespace

    from app.research.agent import source_record
    from app.research.lean import default_table

    def page(url, outlet):
        return SimpleNamespace(url=url, final_url=url, title="T", outlet=outlet, domain=url.split("/")[2],
                               published_at=None, retrieved_at="2026-11-29")

    table = default_table()
    assert source_record("s1", page("https://www.denvergazette.com/a", "Denvergazette"), table)["outlet"] == "The Denver Gazette"
    assert source_record("s2", page("https://unlisted.example/a", "Unlisted Blog"), table)["outlet"] == "Unlisted Blog"
