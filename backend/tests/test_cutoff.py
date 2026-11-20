"""Sources only from before election day (RESEARCH_SPEC.md section 8.8)."""

import json
from datetime import date

import httpx
import pytest

from app.research.cutoff import ELECTION_DAY, later_date_in, published_after, sources_before
from app.research.fetch import FetchedPage
from app.research.lean import default_table
from app.research.prompts import build_request, chat_material_intro
from app.research.search import BraveSearch, SearchResult, TavilySearch, date_range, keep_before
from app.research.store import CachingFetcher, ResearchStore
from app.research.tools import AFTER_CUTOFF, ResearchTools
from tests.test_agent import (
    CONTEST,
    Q_RATE,
    RESEARCH_TURNS,
    FakeSafeFetcher,
    bio_claim,
    make_agent,
    measure_draft,
    submit,
)
from tests.test_chat import ask, make_client, FakeChatModel, CID
from tests.test_research_api import result_for
from tests.test_search import transport

AFTER = date(2026, 11, 20)  # the day of the fetch in these tests


@pytest.fixture
def store(tmp_path):
    return ResearchStore(tmp_path / "research.db")


# ---------------------------------------------------------------- configuration and dates


def test_cutoff_defaults_to_election_day_and_can_be_set_or_turned_off(monkeypatch):
    monkeypatch.delenv("KYV_SOURCES_BEFORE", raising=False)
    assert sources_before() == ELECTION_DAY == date(2026, 11, 3)
    monkeypatch.setenv("KYV_SOURCES_BEFORE", "2026-10-15")
    assert sources_before() == date(2026, 10, 15)
    monkeypatch.setenv("KYV_SOURCES_BEFORE", "off")
    assert sources_before() is None


@pytest.mark.parametrize("value, late", [
    ("2026-11-03", True), ("2026-11-05T08:00:00Z", True), ("2026-11-02T23:59:00", False), ("2026-10-01", False),
    (None, False), ("", False), ("sometime", False),
])
def test_published_after(value, late):
    assert published_after(value, ELECTION_DAY) is late
    assert published_after(value, None) is False


@pytest.mark.parametrize("text, found", [
    ("Unofficial results 11/4/2026 2:15:39 AM Page: 14 of 18", date(2026, 11, 4)),
    ("Updated November 5, 2026 at 9 a.m.", date(2026, 11, 5)),
    ("As of Nov. 13th, 2026 the count continues.", date(2026, 11, 13)),
    ("Posted 2026-11-06.", date(2026, 11, 6)),
    ("Election day is November 3, 2026.", None),  # pre-election pages name election day
    ("The tax starts January 1, 2027.", None),  # a future date as of the fetch
    ("Ballots mailed Oct. 9, 2026.", None),
    ("Bad date 13/45/2026 and Nov. 31, 2026.", None),
    ("Nov 4 with no year.", None),
])
def test_later_date_in(text, found):
    assert later_date_in(text, ELECTION_DAY, AFTER) == found


def test_prompts_give_the_research_date():
    assert build_request("x", ELECTION_DAY) == (
        "Research contest x. Research date: November 2, 2026, before election day. "
        "Use only sources published before November 3, 2026."
    )
    assert build_request("x", None) == "Research contest x."
    assert "Research date: November 2, 2026" in chat_material_intro({"id": "x"}, ELECTION_DAY)
    assert "Research date" not in chat_material_intro({"id": "x"}, None)


# ---------------------------------------------------------------- search


def test_date_range_ends_the_day_before_the_cutoff():
    assert date_range("any", ELECTION_DAY) == (date(2000, 1, 1), date(2026, 11, 2))
    assert date_range("month", ELECTION_DAY) == (date(2026, 10, 2), date(2026, 11, 2))
    assert date_range("year", ELECTION_DAY) == (date(2025, 11, 2), date(2026, 11, 2))


def test_keep_before_drops_dated_results_on_or_after_the_cutoff():
    def result(day):
        return SearchResult("t", f"https://x.com/{day}", "x.com", "s", day)

    kept = keep_before([result("2026-10-30"), result("2026-11-03"), result(None), result("2026-11-04T10:00:00")], ELECTION_DAY)
    assert [r.published_at for r in kept] == ["2026-10-30", None]


async def test_brave_asks_for_a_custom_range_and_drops_late_results():
    seen = {}

    def handler(request: httpx.Request):
        seen["params"] = dict(request.url.params)
        return httpx.Response(200, json={"web": {"results": [
            {"url": "https://a.com/1", "title": "Before", "description": "d", "page_age": "2026-10-20T00:00:00"},
            {"url": "https://a.com/2", "title": "After", "description": "d", "page_age": "2026-11-04T00:00:00"},
        ]}})

    results = await BraveSearch(api_key="k", transport=transport(handler)).search("q", "month", before=ELECTION_DAY)
    assert seen["params"]["freshness"] == "2026-10-02to2026-11-02"
    assert [r.title for r in results] == ["Before"]


async def test_tavily_asks_for_a_date_window_instead_of_time_range():
    seen = {}

    def handler(request: httpx.Request):
        seen["body"] = json.loads(request.read())
        return httpx.Response(200, json={"results": [
            {"url": "https://a.com/1", "title": "After", "content": "c", "published_date": "2026-11-05"},
        ]})

    results = await TavilySearch(api_key="k", transport=transport(handler)).search("q", "year", before=ELECTION_DAY)
    assert (seen["body"]["start_date"], seen["body"]["end_date"]) == ("2025-11-02", "2026-11-02")
    assert "time_range" not in seen["body"]
    assert results == []


# ---------------------------------------------------------------- research tools


LATE = "https://coloradosun.com/2026/11/04/results/"
UNDATED_RESULTS = "https://county.example.gov/results.pdf"
EARLY = "https://coloradosun.com/2026/10/20/preview/"


def tools_for(store, *, before=ELECTION_DAY):
    pages = {
        LATE: FetchedPage(url=LATE, final_url=LATE, domain="coloradosun.com", content_type="text/html",
                          title="Results", outlet="The Colorado Sun", published_at="2026-11-04", text="Voters approved it."),
        UNDATED_RESULTS: FetchedPage(url=UNDATED_RESULTS, final_url=UNDATED_RESULTS, domain="county.example.gov",
                                     content_type="application/pdf", title="", outlet="", published_at=None,
                                     text="Unofficial results 11/4/2026 2:15:39 AM. Yes 33,536 No 31,388."),
        EARLY: FetchedPage(url=EARLY, final_url=EARLY, domain="coloradosun.com", content_type="text/html",
                           title="Preview", outlet="The Colorado Sun", published_at="2026-10-20",
                           text="Election day is November 3, 2026. The tax would start January 1, 2027."),
    }
    run_id = store.start_run("build", CONTEST["id"], "v", "m")
    return ResearchTools(
        store=store, run_id=run_id, contest=CONTEST, search=None, fetcher=CachingFetcher(store, FakeSafeFetcher(pages)),
        lean=default_table(), before=before, today=lambda: AFTER,
    ), run_id


async def test_fetch_refuses_pages_from_after_the_cutoff(store):
    tools, run_id = tools_for(store)
    late = await tools.run("fetch_page", {"url": LATE, "start": None, "find": None})
    assert late.is_error and late.content == (
        f"{AFTER_CUTOFF}: this page was published 2026-11-04. Use only sources from before 2026-11-03."
    )
    undated = await tools.run("fetch_page", {"url": UNDATED_RESULTS, "start": None, "find": None})
    assert undated.is_error and "mentions 2026-11-04, after the research date" in undated.content
    early = await tools.run("fetch_page", {"url": EARLY, "start": None, "find": None})
    assert not early.is_error and json.loads(early.content)["source_id"] == "s1"
    assert [s.source_id for s in store.sources_for_run(run_id)] == ["s1"]  # refused pages are not sources
    assert len(tools._urls) == 1  # and do not use the page budget


async def test_fetch_takes_any_page_with_the_cutoff_off(store):
    tools, _ = tools_for(store, before=None)
    assert not (await tools.run("fetch_page", {"url": LATE, "start": None, "find": None})).is_error


async def test_search_passes_the_cutoff_to_the_provider(store):
    class Recording:
        name = "rec"

        async def search(self, query, recency="any", before=None):
            self.before = before
            return []

    provider = Recording()
    tools, _ = tools_for(store)
    tools.search = provider
    await tools.run("search_web", {"query": "q", "recency": "any"})
    assert provider.before == ELECTION_DAY


# ---------------------------------------------------------------- results


async def test_build_records_the_cutoff_and_drops_any_outcome(store):
    draft = measure_draft()
    draft["outcome"] = {"result": "passed", "detail": "It passed.", "claims": [bio_claim("c9", "It raises the rate.", ("s1", Q_RATE))]}
    agent, _ = make_agent(store, [*RESEARCH_TURNS, submit(draft)])
    result = (await agent.build(CONTEST)).result
    assert result["sources_before"] == "2026-11-03"
    assert result["outcome"] is None


async def test_build_without_a_cutoff_keeps_the_outcome(store, monkeypatch):
    monkeypatch.setenv("KYV_SOURCES_BEFORE", "off")
    draft = measure_draft()
    draft["outcome"] = {"result": "passed", "detail": "It passed.", "claims": [bio_claim("c9", "It raises the rate.", ("s1", Q_RATE))]}
    agent, _ = make_agent(store, [*RESEARCH_TURNS, submit(draft)])
    result = (await agent.build(CONTEST)).result
    assert result["sources_before"] is None
    assert result["outcome"]["result"] == "passed"


@pytest.mark.parametrize("stamp", [None, "2026-11-10"])
def test_a_result_built_with_another_cutoff_is_researched_again(store, stamp):
    run_id = store.start_run("build", CID, "p", "m")
    old = {**result_for(CID), "sources_before": stamp}
    store.save_result(CID, run_id, old["prompt_version"], "m", old)
    store.finish_run(run_id, "succeeded")
    client, log = make_client(store, FakeChatModel())
    assert ask(client).status_code == 200
    assert log == [CID]  # the chat rebuilt it instead of answering from it
    assert client.get(f"/research/{CID}?cached_only=1").json()["sources_before"] == "2026-11-03"
