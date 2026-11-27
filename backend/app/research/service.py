"""Serving research results (RESEARCH_SPEC.md sections 8.1 and 11).

GET /research/{contest_id} goes through ResearchService.get:
1. Unknown contest -> UNKNOWN_CONTEST.
2. A fresh stored result (current prompt version, within the TTL) is returned. Cache hits are never limited.
3. cached_only: the newest stored result, fresh or not, or NOT_BUILT. Never starts a build.
   A result stored with an older SCHEMA_VERSION cannot be served in the current shape, so it counts as
   not stored, in both steps.
4. A build already running for the contest is joined (single flight). Joining is not a new build, so it is
   not rate limited.
5. Otherwise a new build starts, if the client is under the build limit and the API keys are configured.
   The request waits up to `wait_seconds`. On timeout the build keeps running and BUILD_PENDING is returned,
   so the client can ask again later.
"""

import asyncio
import os
from collections.abc import Callable

from app.research.agent import (
    MODEL_REFUSED,
    RESEARCH_FAILED,
    RESEARCH_UNAVAILABLE,
    AnthropicModel,
    ResearchAgent,
    ResearchError,
)
from app.research.contests import UNKNOWN_CONTEST, ContestError, get_contest
from app.research.cutoff import sources_before
from app.research.models import SCHEMA_VERSION
from app.research.prompts import PROMPT_VERSION
from app.research.search import default_provider
from app.research.store import CachingFetcher, ResearchStore, SingleFlight, StoredResult

NOT_BUILT = "NOT_BUILT"
RATE_LIMITED = "RATE_LIMITED"
BUILD_PENDING = "BUILD_PENDING"
WAIT_SECONDS = 300.0

SEARCH_KEYS = {"brave": "BRAVE_API_KEY", "tavily": "TAVILY_API_KEY"}

STATUS = {
    UNKNOWN_CONTEST: 404,
    NOT_BUILT: 404,
    RATE_LIMITED: 429,
    BUILD_PENDING: 504,
    RESEARCH_FAILED: 502,
    MODEL_REFUSED: 502,
    RESEARCH_UNAVAILABLE: 502,
}


class ServiceError(Exception):
    def __init__(self, code: str):
        super().__init__(code)
        self.code = code

    @property
    def status(self) -> int:
        return STATUS[self.code]


def missing_keys() -> list[str]:
    """Environment variables a build needs that are not set. Checked before a build starts, so a missing key
    fails fast instead of after the first model call."""
    provider = os.environ.get("KYV_SEARCH_PROVIDER", "brave").strip().lower()
    needed = ["ANTHROPIC_API_KEY", SEARCH_KEYS.get(provider, "BRAVE_API_KEY")]
    return [name for name in needed if not os.environ.get(name)]


class ResearchService:
    def __init__(
        self,
        *,
        store: ResearchStore,
        agent_factory: Callable[[], ResearchAgent],
        contests: Callable[[str], dict] = get_contest,
        configured: Callable[[], bool] = lambda: not missing_keys(),
        wait_seconds: float = WAIT_SECONDS,
    ):
        self.store = store
        self.agent_factory = agent_factory
        self.contests = contests
        self.configured = configured
        self.wait_seconds = wait_seconds
        self.builds = SingleFlight()

    @classmethod
    def default(cls) -> "ResearchService":
        store = ResearchStore()

        def agent_factory() -> ResearchAgent:
            return ResearchAgent(
                model_client=AnthropicModel(), store=store, search=default_provider(), fetcher=CachingFetcher(store)
            )

        return cls(store=store, agent_factory=agent_factory)

    async def get(self, contest_id: str, *, cached_only: bool = False, allow_build: Callable[[], bool]) -> dict:
        try:
            contest = self.contests(contest_id)
        except ContestError as exc:
            # CONTESTS_UNAVAILABLE (the contest file is missing or broken) is reported as RESEARCH_UNAVAILABLE
            raise ServiceError(UNKNOWN_CONTEST if exc.code == UNKNOWN_CONTEST else RESEARCH_UNAVAILABLE) from None

        fresh = await asyncio.to_thread(self.store.get_fresh_result, contest_id, PROMPT_VERSION)
        if _current(fresh):
            return fresh.result
        if cached_only:
            stored = await asyncio.to_thread(self.store.get_result, contest_id)
            if not _current(stored):
                raise ServiceError(NOT_BUILT)
            return stored.result

        if not self.builds.running(contest_id):
            if not self.configured():
                raise ServiceError(RESEARCH_UNAVAILABLE)
            if not allow_build():
                raise ServiceError(RATE_LIMITED)
        try:
            return await asyncio.wait_for(self.builds.run(contest_id, lambda: self._build(contest)), self.wait_seconds)
        except TimeoutError:
            raise ServiceError(BUILD_PENDING) from None
        except ResearchError as exc:
            raise ServiceError(exc.code if exc.code in (MODEL_REFUSED, RESEARCH_UNAVAILABLE) else RESEARCH_FAILED) from None
        except Exception:  # the run is already marked failed by the agent; the client gets a stable code
            raise ServiceError(RESEARCH_FAILED) from None

    async def cached(self, contest_id: str) -> StoredResult | None:
        """The newest stored result in the current schema, fresh or not. The chat answers from it, so a prompt
        version bump does not make every chat question wait for a rebuild."""
        stored = await asyncio.to_thread(self.store.get_result, contest_id)
        return stored if _current(stored) else None

    async def _build(self, contest: dict) -> dict:
        outcome = await self.agent_factory().build(contest)
        return outcome.result


def _current(stored) -> bool:
    """Current schema, and built with the configured research date, so a result that may cite post-election
    pages is never served while the cutoff is on (RESEARCH_SPEC.md section 8.8)."""
    cutoff = sources_before()
    return (
        stored is not None
        and stored.result.get("schema_version") == SCHEMA_VERSION
        and stored.result.get("sources_before") == (cutoff.isoformat() if cutoff else None)
    )
