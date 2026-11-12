import asyncio

import httpx
import pytest

from app.research import search as search_module
from app.research.search import (
    NOT_CONFIGURED,
    RATE_LIMITED,
    SEARCH_ERROR,
    BraveSearch,
    Pacer,
    SearchError,
    TavilySearch,
    default_provider,
    domain_of,
    parse_brave,
    parse_tavily,
)


@pytest.fixture(autouse=True)
def no_brave_pacing(monkeypatch):
    monkeypatch.setattr(search_module, "BRAVE_PACER", Pacer(0))


def transport(handler):
    return httpx.MockTransport(handler)


class FakeClock:
    def __init__(self):
        self.now = 100.0
        self.sleeps = []

    def __call__(self):
        return self.now

    async def sleep(self, seconds):
        self.sleeps.append(round(seconds, 3))
        self.now += seconds


async def test_pacer_spaces_calls_by_interval():
    clock = FakeClock()
    pacer = Pacer(1.0, clock=clock, sleep=clock.sleep)
    await pacer.wait()
    await pacer.wait()
    clock.now += 0.25
    await pacer.wait()
    assert clock.sleeps == [1.0, 0.75]


async def test_pacer_does_not_wait_after_a_long_gap():
    clock = FakeClock()
    pacer = Pacer(1.0, clock=clock, sleep=clock.sleep)
    await pacer.wait()
    clock.now += 5
    await pacer.wait()
    assert clock.sleeps == []


async def test_pacer_serializes_concurrent_callers():
    clock = FakeClock()
    pacer = Pacer(1.0, clock=clock, sleep=clock.sleep)
    await asyncio.gather(*(pacer.wait() for _ in range(3)))
    assert clock.sleeps == [1.0, 1.0]


async def test_brave_waits_on_its_pacer_before_each_request():
    calls = []

    class RecordingPacer:
        async def wait(self):
            calls.append("wait")

    def handler(request):
        calls.append("request")
        return httpx.Response(200, json={"web": {"results": []}})

    provider = BraveSearch(api_key="k", transport=transport(handler), pacer=RecordingPacer())
    await provider.search("a")
    await provider.search("b")
    assert calls == ["wait", "request", "wait", "request"]


def test_brave_instances_share_the_module_pacer(monkeypatch):
    shared = Pacer(0)
    monkeypatch.setattr(search_module, "BRAVE_PACER", shared)
    assert BraveSearch(api_key="k")._pacer is shared
    assert BraveSearch(api_key="k")._pacer is shared


def test_default_provider_is_brave(monkeypatch):
    monkeypatch.delenv("KYV_SEARCH_PROVIDER", raising=False)
    assert isinstance(default_provider(), BraveSearch)
    monkeypatch.setenv("KYV_SEARCH_PROVIDER", "Tavily")
    assert isinstance(default_provider(), TavilySearch)
    monkeypatch.setenv("KYV_SEARCH_PROVIDER", "bing")
    with pytest.raises(ValueError):
        default_provider()


def test_domain_of_strips_www_and_lowercases():
    assert domain_of("https://WWW.Ballotpedia.org/Colorado") == "ballotpedia.org"
    assert domain_of("https://leg.colorado.gov/x") == "leg.colorado.gov"


def test_parse_tavily_cleans_and_skips_bad_urls():
    payload = {
        "results": [
            {"title": "A &amp; B", "url": "https://www.example.com/a", "content": "<b>x</b>  y", "published_date": "2026-10-01"},
            {"title": "bad", "url": "ftp://example.com/file", "content": ""},
        ]
    }
    results = parse_tavily(payload)
    assert len(results) == 1
    assert results[0].title == "A & B"
    assert results[0].domain == "example.com"
    assert results[0].snippet == "x y"
    assert results[0].published_at == "2026-10-01"


def test_parse_brave_strips_highlight_tags():
    payload = {"web": {"results": [{"title": "T", "url": "https://coloradosun.com/a", "description": "about <strong>Amendment 81</strong>", "page_age": "2026-10-02T00:00:00"}]}}
    results = parse_brave(payload)
    assert results[0].snippet == "about Amendment 81"
    assert results[0].published_at == "2026-10-02T00:00:00"


def test_parsers_handle_empty_payloads():
    assert parse_tavily({}) == []
    assert parse_brave({}) == []
    assert parse_brave({"web": None}) == []


async def test_tavily_sends_bearer_key_and_time_range():
    seen = {}

    def handler(request: httpx.Request):
        seen["auth"] = request.headers.get("authorization")
        seen["body"] = request.read().decode()
        return httpx.Response(200, json={"results": []})

    await TavilySearch(api_key="k", transport=transport(handler)).search("Amendment 81", recency="year")
    assert seen["auth"] == "Bearer k"
    assert '"time_range": "year"' in seen["body"] or '"time_range":"year"' in seen["body"]


async def test_brave_sends_token_header_and_freshness():
    seen = {}

    def handler(request: httpx.Request):
        seen["token"] = request.headers.get("x-subscription-token")
        seen["params"] = dict(request.url.params)
        return httpx.Response(200, json={"web": {"results": []}})

    await BraveSearch(api_key="k", transport=transport(handler)).search("Amendment 81", recency="month")
    assert seen["token"] == "k"
    assert seen["params"]["freshness"] == "pm"
    assert seen["params"]["q"] == "Amendment 81"
    assert "k" not in str(seen["params"].values())


@pytest.mark.parametrize("provider_cls", [TavilySearch, BraveSearch])
async def test_rate_limit_maps_to_rate_limited(provider_cls):
    provider = provider_cls(api_key="k", transport=transport(lambda r: httpx.Response(429)))
    with pytest.raises(SearchError) as error:
        await provider.search("q")
    assert error.value.code == RATE_LIMITED


@pytest.mark.parametrize("provider_cls", [TavilySearch, BraveSearch])
async def test_server_error_and_timeout_map_to_search_error(provider_cls):
    provider = provider_cls(api_key="k", transport=transport(lambda r: httpx.Response(500)))
    with pytest.raises(SearchError) as error:
        await provider.search("q")
    assert error.value.code == SEARCH_ERROR

    def slow(request):
        raise httpx.ReadTimeout("slow")

    with pytest.raises(SearchError) as error:
        await provider_cls(api_key="k", transport=transport(slow)).search("q")
    assert error.value.code == SEARCH_ERROR


@pytest.mark.parametrize("provider_cls", [TavilySearch, BraveSearch])
async def test_missing_key_and_bad_query(provider_cls, monkeypatch):
    monkeypatch.delenv("TAVILY_API_KEY", raising=False)
    monkeypatch.delenv("BRAVE_API_KEY", raising=False)
    with pytest.raises(SearchError) as error:
        await provider_cls().search("q")
    assert error.value.code == NOT_CONFIGURED
    with pytest.raises(SearchError) as error:
        await provider_cls(api_key="k", transport=transport(lambda r: httpx.Response(200))).search("x" * 201)
    assert error.value.code == SEARCH_ERROR
