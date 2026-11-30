import asyncio
import json

import pytest

from app.research.contests import (
    CONTESTS_UNAVAILABLE,
    UNKNOWN_CONTEST,
    ContestError,
    candidate_id,
    get_contest,
    load_contests,
    parse_contests,
)
from app.research.fetch import FetchedPage
from app.research.lean import default_table
from app.research.search import MAX_QUERY_CHARS
from app.research.store import CachingFetcher, ResearchStore
from app.research.tools import RESEARCH_TOOLS, SUBMIT_RESULT, TOOL_DEFINITIONS, Budgets, ResearchTools
from tests.test_agent import BLUE_BOOK, CONTEST, SUN, FakeSafeFetcher, FakeSearch

LONG = "https://leg.colorado.gov/long.pdf"


@pytest.fixture
def store(tmp_path):
    return ResearchStore(tmp_path / "research.db")


def make_tools(store, *, search=None, budgets=Budgets(), clock=lambda: 0.0):
    safe = FakeSafeFetcher()
    text = "x" * 50_000 + " Amendment 99 starts here. " + "y" * 50_000
    safe.pages[LONG] = FetchedPage(url=LONG, final_url=LONG, domain="leg.colorado.gov", content_type="application/pdf",
                                   title="Blue Book", outlet="Legislative Council", published_at=None, text=text)
    run_id = store.start_run("build", CONTEST["id"], "v", "m")
    tools = ResearchTools(store=store, run_id=run_id, contest=CONTEST, search=search or FakeSearch(),
                          fetcher=CachingFetcher(store, safe), lean=default_table(), budgets=budgets, clock=clock)
    return tools, safe


def body(outcome):
    assert not outcome.is_error, outcome.content
    return json.loads(outcome.content)


# ---------------------------------------------------------------- definitions


def test_tool_definitions_are_strict_sorted_and_closed():
    names = [t["name"] for t in TOOL_DEFINITIONS]
    assert names == sorted(names) == ["fetch_page", "get_contest", "get_source_lean", "search_web", "submit_result"]
    assert RESEARCH_TOOLS == set(names) - {SUBMIT_RESULT}
    for definition in TOOL_DEFINITIONS:
        # submit_result's grammar is too large for strict mode (live check 2026-11-14); the agent validates it.
        assert definition["strict"] is (definition["name"] != SUBMIT_RESULT)
        schema = definition["input_schema"]
        assert schema["type"] == "object" and schema["additionalProperties"] is False
        assert set(schema["required"]) == set(schema["properties"])
        assert "eager_input_streaming" not in definition


def test_tool_definitions_have_no_unsupported_constraints():
    text = json.dumps(TOOL_DEFINITIONS)
    for keyword in ('"minLength"', '"maxLength"', '"minimum"', '"maximum"', '"minItems"', '"maxItems"', '"$ref"', '"$defs"'):
        assert keyword not in text


# ---------------------------------------------------------------- dispatch


async def test_get_contest_only_for_this_build(store):
    tools, _ = make_tools(store)
    assert body(await tools.run("get_contest", {"contest_id": CONTEST["id"]}))["title"] == CONTEST["title"]
    other = await tools.run("get_contest", {"contest_id": "co-2026-governor"})
    assert other.is_error and other.content.startswith("UNKNOWN_CONTEST")


async def test_unknown_tool_and_bad_input(store):
    tools, _ = make_tools(store)
    unknown = await tools.run("delete_everything", {})
    assert unknown.is_error and unknown.content.startswith("UNKNOWN_TOOL")
    bad = await tools.run("fetch_page", {"url": BLUE_BOOK})
    assert bad.is_error and bad.content.startswith("BAD_INPUT") and "start" in bad.content
    extra = await tools.run("get_source_lean", {"url_or_domain": "x.com", "profile": "secret"})
    assert extra.is_error and extra.content.startswith("BAD_INPUT")
    negative = await tools.run("fetch_page", {"url": BLUE_BOOK, "start": -5, "find": None})
    assert negative.is_error and "start must be 0 or more" in negative.content


async def test_submit_result_is_not_run_by_the_tools(store):
    tools, _ = make_tools(store)
    outcome = await tools.run(SUBMIT_RESULT, {})
    assert outcome.is_error and outcome.content.startswith("UNKNOWN_TOOL")


async def test_search_adds_lean_and_rejects_long_queries(store):
    search = FakeSearch()
    tools, _ = make_tools(store, search=search)
    out = body(await tools.run("search_web", {"query": "  amendment   99 ", "recency": "month"}))
    assert out["query"] == "amendment 99" and search.queries == [("amendment 99", "month")]
    assert out["results"][0]["kind"] == "news" and out["results"][0]["lean"] == "lean_left"
    long = await tools.run("search_web", {"query": "x" * (MAX_QUERY_CHARS + 1), "recency": "any"})
    assert long.is_error and long.content.startswith("BAD_INPUT")


async def test_search_errors_are_reported_not_raised(store):
    tools, _ = make_tools(store, search=FakeSearch(error="RATE_LIMITED"))
    out = await tools.run("search_web", {"query": "q", "recency": "any"})
    assert out.is_error and out.content.startswith("RATE_LIMITED")


async def test_fetch_registers_one_source_per_url(store):
    tools, safe = make_tools(store)
    first = body(await tools.run("fetch_page", {"url": BLUE_BOOK, "start": None, "find": None}))
    second = body(await tools.run("fetch_page", {"url": SUN, "start": None, "find": None}))
    again = body(await tools.run("fetch_page", {"url": BLUE_BOOK, "start": 5, "find": None}))
    assert (first["source_id"], second["source_id"], again["source_id"]) == ("s1", "s2", "s1")
    assert again["start"] == 5 and safe.calls == [BLUE_BOOK, SUN]
    assert [s.source_id for s in store.sources_for_run(tools.run_id)] == ["s1", "s2"]


async def test_fetch_with_find_jumps_to_the_match(store):
    tools, _ = make_tools(store)
    out = body(await tools.run("fetch_page", {"url": LONG, "start": None, "find": "AMENDMENT 99"}))
    assert out["find"]["matches"] == [50_001]
    assert out["start"] == 50_001 - 500
    assert "Amendment 99 starts here." in out["text"]
    missing = body(await tools.run("fetch_page", {"url": LONG, "start": None, "find": "Amendment 12"}))
    assert missing["find"]["matches"] == [] and missing["start"] == 0


async def test_fetch_failure_is_reported_and_not_registered(store):
    tools, _ = make_tools(store)
    out = await tools.run("fetch_page", {"url": "https://nowhere.example/", "start": None, "find": None})
    assert out.is_error and out.content == "FETCH_ERROR: HTTP 404"
    assert store.sources_for_run(tools.run_id) == []


# ---------------------------------------------------------------- budgets


async def test_tool_call_budget_forces_finish(store):
    tools, _ = make_tools(store, budgets=Budgets(tool_calls=2))
    for _ in range(2):
        assert not (await tools.run("get_source_lean", {"url_or_domain": "x.com"})).is_error
    over = await tools.run("get_source_lean", {"url_or_domain": "x.com"})
    assert over.is_error and "tool call budget used up" in over.content and "submit_result now" in over.content
    assert (tools.budget_hit, tools.must_finish, tools.tool_calls) == ("tool call", True, 2)


async def test_search_budget_blocks_only_search(store):
    tools, _ = make_tools(store, budgets=Budgets(searches=1))
    await tools.run("search_web", {"query": "a", "recency": "any"})
    over = await tools.run("search_web", {"query": "b", "recency": "any"})
    assert over.is_error and "search budget used up" in over.content and "Continue" in over.content
    assert (tools.budget_hit, tools.must_finish) == ("search", False)
    assert not (await tools.run("fetch_page", {"url": BLUE_BOOK, "start": None, "find": None})).is_error


async def test_concurrent_fetches_of_one_new_url_count_once(store):
    tools, safe = make_tools(store, budgets=Budgets(pages=1))
    calls = [tools.run("fetch_page", {"url": BLUE_BOOK, "start": None, "find": None}) for _ in range(2)]
    calls.append(tools.run("fetch_page", {"url": SUN, "start": None, "find": None}))
    first, second, third = await asyncio.gather(*calls)
    assert not first.is_error and not second.is_error
    assert third.is_error and "page budget" in third.content
    assert safe.calls == [BLUE_BOOK]


async def test_time_budget(store):
    now = [0.0]
    tools, _ = make_tools(store, budgets=Budgets(seconds=10), clock=lambda: now[0])
    assert not (await tools.run("get_source_lean", {"url_or_domain": "x.com"})).is_error
    now[0] = 11.0
    over = await tools.run("get_source_lean", {"url_or_domain": "x.com"})
    assert over.is_error and "time budget" in over.content and tools.must_finish


# ---------------------------------------------------------------- contests


def test_parse_contests_list_or_object():
    record = {"id": "co-2026-amendment-81", "type": "measure", "title": "Amendment 81", "number": "81"}
    assert parse_contests([record])["co-2026-amendment-81"]["number"] == "81"
    assert parse_contests({"contests": [record]})["co-2026-amendment-81"]["official_urls"] == []


@pytest.mark.parametrize(
    "data",
    [
        {"nope": []},
        [{"id": "co-2026-x", "type": "measure", "title": "X"}, {"id": "co-2026-x", "type": "measure", "title": "X"}],
        [{"id": "co-2024-x", "type": "measure", "title": "X"}],
        [{"id": "co-2026-Bad_ID", "type": "measure", "title": "X"}],
        # Malformed records (review of #8): these raised a raw pydantic ValidationError before.
        [{"id": "co-2026-x", "type": "measure"}],
        [{"type": "measure", "title": "X"}],
        [{"id": "co-2026-x", "type": "judge", "title": "X"}],
        ["not a record"],
    ],
)
def test_parse_contests_rejects_bad_files(data):
    with pytest.raises(ContestError) as err:
        parse_contests(data)
    assert err.value.code == CONTESTS_UNAVAILABLE


def test_malformed_record_error_names_the_record_and_field():
    with pytest.raises(ContestError) as err:
        parse_contests([{"id": "co-2026-x", "type": "measure"}])
    assert "co-2026-x" in str(err.value) and "title" in str(err.value)


SENATE = {"id": "co-2026-us-senate", "type": "candidate", "title": "US Senate"}


def test_candidate_ids_derived_from_names():
    record = {**SENATE, "candidates": [{"name": "José O'Neil Jr.", "party": "Democratic"}, {"name": "Pat Doe"}]}
    people = parse_contests([record])["co-2026-us-senate"]["candidates"]
    assert [p["id"] for p in people] == ["co-2026-us-senate--jose-o-neil-jr", "co-2026-us-senate--pat-doe"]
    assert people[0]["party"] == "Democratic" and people[1]["party"] is None
    assert candidate_id("co-2026-governor", "  Ann  Smith ") == "co-2026-governor--ann-smith"


def test_explicit_candidate_ids_and_extra_fields_kept():
    record = {**SENATE, "candidates": [{"id": "co-2026-us-senate--pat", "name": "Pat Doe", "ballot_order": 2}]}
    person = parse_contests([record])["co-2026-us-senate"]["candidates"][0]
    assert (person["id"], person["ballot_order"]) == ("co-2026-us-senate--pat", 2)


@pytest.mark.parametrize(
    "candidates",
    [
        [{"name": "Pat Doe"}, {"name": "Pat  Doe"}],  # same slug
        [{"id": "co-2026-governor--pat-doe", "name": "Pat Doe"}],  # another contest's prefix
        [{"id": "pat-doe", "name": "Pat Doe"}],
        [{"id": "co-2026-us-senate--Pat_Doe", "name": "Pat Doe"}],
        [{"name": "???"}],  # empty slug
    ],
)
def test_bad_candidate_ids_are_rejected(candidates):
    with pytest.raises(ContestError) as err:
        parse_contests([{**SENATE, "candidates": candidates}])
    assert err.value.code == CONTESTS_UNAVAILABLE


def test_measure_with_candidates_is_rejected():
    with pytest.raises(ContestError):
        parse_contests([{"id": "co-2026-amendment-81", "type": "measure", "title": "A", "candidates": [{"name": "X"}]}])


def test_parse_contests_requires_type_and_title():
    with pytest.raises(ContestError) as err:
        parse_contests([{"id": "co-2026-x", "type": "referendum", "title": "X"}])
    assert err.value.code == CONTESTS_UNAVAILABLE


def test_get_contest_from_env_path(tmp_path, monkeypatch):
    path = tmp_path / "contests.json"
    path.write_text(json.dumps({"contests": [CONTEST]}))
    monkeypatch.setenv("KYV_CONTESTS_PATH", str(path))
    load_contests.cache_clear()
    try:
        assert get_contest(CONTEST["id"])["title"] == CONTEST["title"]
        with pytest.raises(ContestError) as err:
            get_contest("co-2026-nothing")
        assert err.value.code == UNKNOWN_CONTEST
    finally:
        load_contests.cache_clear()


def test_missing_contest_file(tmp_path, monkeypatch):
    monkeypatch.setenv("KYV_CONTESTS_PATH", str(tmp_path / "missing.json"))
    load_contests.cache_clear()
    try:
        with pytest.raises(ContestError) as err:
            get_contest(CONTEST["id"])
        assert err.value.code == CONTESTS_UNAVAILABLE
    finally:
        load_contests.cache_clear()
