"""Web search providers for the research agent's search_web tool (RESEARCH_SPEC.md section 8.3).

Brave is the default provider (decided 2026-11-12, see RESEARCH_SPEC.md Appendix A).
Tavily stays available through KYV_SEARCH_PROVIDER=tavily and is used by scripts/search_trial.py.
"""

import asyncio
import html
import logging
import os
import re
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Literal, Protocol
from urllib.parse import urlparse

import httpx

# httpx logs full request URLs at INFO. Queries can contain user chat text.
logging.getLogger("httpx").setLevel(logging.WARNING)
logging.getLogger("httpcore").setLevel(logging.WARNING)

TIMEOUT_SECONDS = 10.0
MAX_RESULTS = 8
MAX_QUERY_CHARS = 200

SEARCH_ERROR = "SEARCH_ERROR"
RATE_LIMITED = "RATE_LIMITED"
NOT_CONFIGURED = "NOT_CONFIGURED"

Recency = Literal["any", "year", "month"]

_TAG = re.compile(r"<[^>]+>")


class SearchError(Exception):
    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


@dataclass(frozen=True)
class SearchResult:
    title: str
    url: str
    domain: str
    snippet: str
    published_at: str | None

    def as_dict(self) -> dict:
        return self.__dict__.copy()


class SearchProvider(Protocol):
    name: str

    async def search(self, query: str, recency: Recency = "any") -> list[SearchResult]: ...


def domain_of(url: str) -> str:
    host = (urlparse(url).hostname or "").lower()
    return host[4:] if host.startswith("www.") else host


def clean_text(text: str | None) -> str:
    return " ".join(html.unescape(_TAG.sub("", text or "")).split())


def _check_query(query: str) -> str:
    query = query.strip()
    if not query or len(query) > MAX_QUERY_CHARS:
        raise SearchError(SEARCH_ERROR)
    return query


def _raise_for_status(response: httpx.Response) -> None:
    if response.status_code == 429:
        raise SearchError(RATE_LIMITED)
    if response.status_code >= 400:
        raise SearchError(SEARCH_ERROR)


class TavilySearch:
    name = "tavily"
    URL = "https://api.tavily.com/search"
    TIME_RANGE = {"any": None, "year": "year", "month": "month"}

    def __init__(self, api_key: str | None = None, transport: httpx.AsyncBaseTransport | None = None):
        self._api_key = api_key or os.environ.get("TAVILY_API_KEY")
        self._transport = transport

    async def search(self, query: str, recency: Recency = "any") -> list[SearchResult]:
        if not self._api_key:
            raise SearchError(NOT_CONFIGURED)
        body = {
            "query": _check_query(query),
            "max_results": MAX_RESULTS,
            "search_depth": "basic",
            "topic": "general",
            "include_answer": False,
        }
        if self.TIME_RANGE[recency]:
            body["time_range"] = self.TIME_RANGE[recency]
        headers = {"Authorization": f"Bearer {self._api_key}"}
        try:
            async with httpx.AsyncClient(timeout=TIMEOUT_SECONDS, transport=self._transport) as client:
                response = await client.post(self.URL, json=body, headers=headers)
                _raise_for_status(response)
                payload = response.json()
        except (httpx.HTTPError, ValueError) as error:
            raise SearchError(SEARCH_ERROR) from error
        return parse_tavily(payload)


def parse_tavily(payload: dict) -> list[SearchResult]:
    results = []
    for item in (payload or {}).get("results") or []:
        url = item.get("url") or ""
        if not url.startswith(("http://", "https://")):
            continue
        results.append(
            SearchResult(
                title=clean_text(item.get("title")),
                url=url,
                domain=domain_of(url),
                snippet=clean_text(item.get("content"))[:500],
                published_at=item.get("published_date") or None,
            )
        )
    return results[:MAX_RESULTS]


class Pacer:
    """Spaces calls at least `interval` seconds apart, across every caller in the process."""

    def __init__(
        self,
        interval: float,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ):
        self.interval = interval
        self._clock = clock
        self._sleep = sleep
        self._next = 0.0
        self._lock: asyncio.Lock | None = None
        self._loop: asyncio.AbstractEventLoop | None = None

    def _get_lock(self) -> asyncio.Lock:
        loop = asyncio.get_running_loop()
        if self._lock is None or self._loop is not loop:
            self._lock, self._loop = asyncio.Lock(), loop
        return self._lock

    async def wait(self) -> None:
        async with self._get_lock():
            now = self._clock()
            if now < self._next:
                await self._sleep(self._next - now)
                now = self._clock()
            self._next = max(now, self._next) + self.interval


# Brave's free plan allows 1 request per second per account, so one pacer is shared by every BraveSearch.
BRAVE_PACER = Pacer(float(os.environ.get("KYV_BRAVE_MIN_INTERVAL", "1.05")))


class BraveSearch:
    name = "brave"
    URL = "https://api.search.brave.com/res/v1/web/search"
    FRESHNESS = {"any": None, "year": "py", "month": "pm"}

    def __init__(
        self,
        api_key: str | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
        pacer: Pacer | None = None,
    ):
        self._api_key = api_key or os.environ.get("BRAVE_API_KEY")
        self._transport = transport
        self._pacer = pacer or BRAVE_PACER

    async def search(self, query: str, recency: Recency = "any") -> list[SearchResult]:
        if not self._api_key:
            raise SearchError(NOT_CONFIGURED)
        params = {"q": _check_query(query), "count": MAX_RESULTS, "country": "US", "search_lang": "en"}
        await self._pacer.wait()
        if self.FRESHNESS[recency]:
            params["freshness"] = self.FRESHNESS[recency]
        headers = {"X-Subscription-Token": self._api_key, "Accept": "application/json"}
        try:
            async with httpx.AsyncClient(timeout=TIMEOUT_SECONDS, transport=self._transport) as client:
                response = await client.get(self.URL, params=params, headers=headers)
                _raise_for_status(response)
                payload = response.json()
        except (httpx.HTTPError, ValueError) as error:
            raise SearchError(SEARCH_ERROR) from error
        return parse_brave(payload)


def parse_brave(payload: dict) -> list[SearchResult]:
    results = []
    for item in ((payload or {}).get("web") or {}).get("results") or []:
        url = item.get("url") or ""
        if not url.startswith(("http://", "https://")):
            continue
        results.append(
            SearchResult(
                title=clean_text(item.get("title")),
                url=url,
                domain=domain_of(url),
                snippet=clean_text(item.get("description"))[:500],
                published_at=item.get("page_age") or None,
            )
        )
    return results[:MAX_RESULTS]


PROVIDERS = {"brave": BraveSearch, "tavily": TavilySearch}


def default_provider() -> SearchProvider:
    """The provider named by KYV_SEARCH_PROVIDER, Brave when unset."""
    name = os.environ.get("KYV_SEARCH_PROVIDER", "brave").strip().lower()
    if name not in PROVIDERS:
        raise ValueError(f"Unknown KYV_SEARCH_PROVIDER: {name}")
    return PROVIDERS[name]()
