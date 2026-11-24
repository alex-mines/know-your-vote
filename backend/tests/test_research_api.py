import asyncio
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from app.ratelimit import RateLimiter
from app.research import service as service_module
from app.research.agent import MODEL_ERROR, MODEL_REFUSED, RESEARCH_UNAVAILABLE, ResearchError
from app.research.contests import CONTESTS_UNAVAILABLE, UNKNOWN_CONTEST, ContestError
from app.research.prompts import PROMPT_VERSION
from app.research.service import BUILD_PENDING, ResearchService, ServiceError, missing_keys
from app.research.store import ResearchStore
from tests.test_api import RESULT, FakeGeocoder, FakeHelper

CONTESTS = {
    "co-2026-amendment-87": {"id": "co-2026-amendment-87", "type": "measure", "title": "Amendment 87"},
    "co-2026-amendment-84": {"id": "co-2026-amendment-84", "type": "measure", "title": "Amendment 84"},
}


def lookup(contest_id):
    if contest_id not in CONTESTS:
        raise ContestError(UNKNOWN_CONTEST, contest_id)
    return CONTESTS[contest_id]


def result_for(contest_id, built_at="2026-11-14T12:00:00+00:00"):
    return {
        "schema_version": 2, "contest_id": contest_id, "contest_type": "measure", "built_at": built_at,
        "prompt_version": PROMPT_VERSION, "model": "claude-opus-5-5", "candidate": None,
        "measure": {
            "number": "Amendment 87", "title": "Graduated Income Tax",
            "summary": [{"id": "c1", "text": "It creates a graduated income tax.",
                         "citations": [{"source_id": "s1", "quote": "creates a graduated income tax starting in 2027.",
                                        "verified": True}],
                         "topic_ids": ["taxes_spending"]}],
            "yes_effect": [], "no_effect": [], "fiscal_impact": [], "supporters": [], "opponents": [],
            "arguments_for": [], "arguments_against": [], "topic_ids": ["taxes_spending"], "full_text_url": None,
        },
        "gaps": [], "conflicts": [],
        "balance": {"left": 0, "center": 0, "right": 0, "unrated": 0, "balanced": False, "note": "x"},
        "sources": [{"id": "s1", "url": "https://leg.colorado.gov/x", "title": "Blue Book", "outlet": "Legislative Council",
                     "domain": "leg.colorado.gov", "kind": "official", "lean": "unrated", "lean_provenance": "none",
                     "lean_url": None, "published_at": None, "retrieved_at": "2026-11-14T00:00:00+00:00"}],
        "outcome": None,
        "sources_before": "2026-11-03",
    }


class FakeAgent:
    """Stands in for ResearchAgent: stores a result like a real build would."""

    def __init__(self, store, log, error=None, gate=None):
        self.store, self.log, self.error, self.gate = store, log, error, gate

    async def build(self, contest):
        self.log.append(contest["id"])
        if self.gate is not None:
            await self.gate.wait()
        if self.error is not None:
            raise self.error
        run_id = self.store.start_run("build", contest["id"], PROMPT_VERSION, "claude-opus-5-5")
        result = result_for(contest["id"])
        self.store.save_result(contest["id"], run_id, PROMPT_VERSION, "claude-opus-5-5", result)
        self.store.finish_run(run_id, "succeeded")
        return SimpleNamespace(result=result)


@pytest.fixture
def store(tmp_path):
    return ResearchStore(tmp_path / "research.db")


def make_service(store, *, error=None, gate=None, configured=True, wait_seconds=5.0, contests=lookup):
    log = []
    service = ResearchService(
        store=store,
        agent_factory=lambda: FakeAgent(store, log, error, gate),
        contests=contests,
        configured=lambda: configured,
        wait_seconds=wait_seconds,
    )
    return service, log


def make_client(service, build_limit=5):
    app = create_app(FakeGeocoder(RESULT), FakeHelper(), research=service, build_limiter=RateLimiter(limit=build_limit, window_seconds=3600))
    return TestClient(app)


def store_result(store, contest_id, prompt_version=PROMPT_VERSION):
    run_id = store.start_run("build", contest_id, prompt_version, "m")
    store.save_result(contest_id, run_id, prompt_version, "m", {**result_for(contest_id), "prompt_version": prompt_version})
    store.finish_run(run_id, "succeeded")


# ---------------------------------------------------------------- HTTP


def test_unknown_contest_is_404(store):
    service, log = make_service(store)
    response = make_client(service).get("/research/co-2026-nothing")
    assert response.status_code == 404 and response.json() == {"detail": {"code": "UNKNOWN_CONTEST"}}
    assert log == []


def test_cache_miss_builds_then_serves_from_cache(store):
    service, log = make_service(store)
    client = make_client(service)
    first = client.get("/research/co-2026-amendment-87")
    assert first.status_code == 200
    assert first.json()["contest_id"] == "co-2026-amendment-87"
    assert first.json()["measure"]["summary"][0]["citations"][0]["verified"] is True
    second = client.get("/research/co-2026-amendment-87")
    assert second.status_code == 200 and second.json() == first.json()
    assert log == ["co-2026-amendment-87"]


def test_fresh_result_is_served_without_building_or_rate_limit(store):
    store_result(store, "co-2026-amendment-87")
    service, log = make_service(store, configured=False)
    client = make_client(service, build_limit=0)
    for _ in range(3):
        assert client.get("/research/co-2026-amendment-87").status_code == 200
    assert log == []


def test_stale_prompt_version_triggers_a_rebuild(store):
    store_result(store, "co-2026-amendment-87", prompt_version="research-old")
    service, log = make_service(store)
    response = make_client(service).get("/research/co-2026-amendment-87")
    assert response.status_code == 200 and response.json()["prompt_version"] == PROMPT_VERSION
    assert log == ["co-2026-amendment-87"]


def test_cached_only_never_builds(store):
    service, log = make_service(store)
    client = make_client(service)
    missing = client.get("/research/co-2026-amendment-87", params={"cached_only": "1"})
    assert missing.status_code == 404 and missing.json() == {"detail": {"code": "NOT_BUILT"}}
    store_result(store, "co-2026-amendment-87", prompt_version="research-old")
    stale = client.get("/research/co-2026-amendment-87", params={"cached_only": "true"})
    assert stale.status_code == 200 and stale.json()["prompt_version"] == "research-old"
    assert log == []


def old_schema(contest_id):
    result = result_for(contest_id)
    result["schema_version"] = 1
    del result["measure"]["summary"][0]["topic_ids"]
    return result


def test_old_schema_result_is_not_served(store):
    service, log = make_service(store)
    client = make_client(service)
    run_id = store.start_run("build", "co-2026-amendment-87", PROMPT_VERSION, "claude-opus-5-5")
    store.save_result("co-2026-amendment-87", run_id, PROMPT_VERSION, "claude-opus-5-5", old_schema("co-2026-amendment-87"))
    store.finish_run(run_id, "succeeded")
    cached = client.get("/research/co-2026-amendment-87", params={"cached_only": "1"})
    assert cached.status_code == 404 and cached.json() == {"detail": {"code": "NOT_BUILT"}}
    rebuilt = client.get("/research/co-2026-amendment-87")
    assert rebuilt.status_code == 200 and rebuilt.json()["schema_version"] == 2
    assert log == ["co-2026-amendment-87"]


def test_new_builds_are_rate_limited_per_client(store):
    service, log = make_service(store)
    client = make_client(service, build_limit=1)
    assert client.get("/research/co-2026-amendment-87").status_code == 200
    limited = client.get("/research/co-2026-amendment-84")
    assert limited.status_code == 429 and limited.json() == {"detail": {"code": "RATE_LIMITED"}}
    assert client.get("/research/co-2026-amendment-87").status_code == 200  # cache hit, not limited
    other = client.get("/research/co-2026-amendment-84", headers={"x-forwarded-for": "203.0.113.9"})
    assert other.status_code == 200
    assert log == ["co-2026-amendment-87", "co-2026-amendment-84"]


def test_missing_keys_is_502_before_any_build(store):
    service, log = make_service(store, configured=False)
    response = make_client(service).get("/research/co-2026-amendment-87")
    assert response.status_code == 502 and response.json() == {"detail": {"code": "RESEARCH_UNAVAILABLE"}}
    assert log == []


@pytest.mark.parametrize(
    "error, code",
    [
        (ResearchError(MODEL_REFUSED, "cyber"), "MODEL_REFUSED"),
        (ResearchError(RESEARCH_UNAVAILABLE, "key"), "RESEARCH_UNAVAILABLE"),
        (ResearchError(MODEL_ERROR, "HTTP 500"), "RESEARCH_FAILED"),
        (ResearchError("RESEARCH_FAILED", "no page"), "RESEARCH_FAILED"),
        (RuntimeError("boom"), "RESEARCH_FAILED"),
    ],
)
def test_build_failures_map_to_stable_codes(store, error, code):
    service, _ = make_service(store, error=error)
    response = make_client(service).get("/research/co-2026-amendment-87")
    assert response.status_code == 502 and response.json() == {"detail": {"code": code}}
    assert store.get_result("co-2026-amendment-87") is None


def test_broken_contest_file_is_research_unavailable(store):
    def broken(contest_id):
        raise ContestError(CONTESTS_UNAVAILABLE, "missing file")

    service, _ = make_service(store, contests=broken)
    response = make_client(service).get("/research/co-2026-amendment-87")
    assert response.status_code == 502 and response.json()["detail"]["code"] == "RESEARCH_UNAVAILABLE"


def test_response_has_exactly_the_result_fields(store):
    service, _ = make_service(store)
    body = make_client(service).get("/research/co-2026-amendment-87").json()
    assert set(body) == set(result_for("x"))


def test_app_does_not_open_the_research_store_until_used(monkeypatch, store):
    calls = []
    service, _ = make_service(store)

    def default():
        calls.append(1)
        return service

    monkeypatch.setattr(ResearchService, "default", staticmethod(default))
    client = TestClient(create_app(FakeGeocoder(RESULT), FakeHelper()))
    assert calls == []
    assert client.get("/health").status_code == 200 and calls == []
    assert client.get("/research/co-2026-amendment-87").status_code == 200
    assert client.get("/research/co-2026-amendment-87").status_code == 200
    assert calls == [1]


# ---------------------------------------------------------------- service: concurrency and timeouts


async def test_concurrent_requests_share_one_build(store):
    gate = asyncio.Event()
    service, log = make_service(store, gate=gate)
    allowed = []

    def allow():
        allowed.append(1)
        return len(allowed) <= 1  # only one new build allowed

    calls = [service.get("co-2026-amendment-87", allow_build=allow) for _ in range(3)]
    tasks = [asyncio.ensure_future(c) for c in calls]
    await asyncio.sleep(0.05)
    gate.set()
    results = await asyncio.gather(*tasks)
    assert log == ["co-2026-amendment-87"]
    assert all(r == results[0] for r in results)
    assert allowed == [1]  # joining a running build is not a new build


async def test_timeout_returns_pending_and_build_continues(store):
    gate = asyncio.Event()
    service, log = make_service(store, gate=gate, wait_seconds=0.05)
    with pytest.raises(ServiceError) as err:
        # the outer wait_for turns a missing timeout into a failure instead of a hung test
        await asyncio.wait_for(service.get("co-2026-amendment-87", allow_build=lambda: True), 2)
    assert err.value.code == BUILD_PENDING and err.value.status == 504
    assert service.builds.running("co-2026-amendment-87")
    gate.set()
    await asyncio.sleep(0.05)
    assert store.get_fresh_result("co-2026-amendment-87", PROMPT_VERSION) is not None
    assert (await service.get("co-2026-amendment-87", allow_build=lambda: False))["contest_id"] == "co-2026-amendment-87"
    assert log == ["co-2026-amendment-87"]


async def test_failed_build_can_be_retried(store):
    service, log = make_service(store, error=ResearchError(MODEL_ERROR, "HTTP 529"))
    for _ in range(2):
        with pytest.raises(ServiceError):
            await service.get("co-2026-amendment-87", allow_build=lambda: True)
    assert log == ["co-2026-amendment-87", "co-2026-amendment-87"]


# ---------------------------------------------------------------- configuration


@pytest.mark.parametrize(
    "env, missing",
    [
        ({"ANTHROPIC_API_KEY": "a", "BRAVE_API_KEY": "b"}, []),
        ({"BRAVE_API_KEY": "b"}, ["ANTHROPIC_API_KEY"]),
        ({"ANTHROPIC_API_KEY": "a"}, ["BRAVE_API_KEY"]),
        ({"ANTHROPIC_API_KEY": "a", "KYV_SEARCH_PROVIDER": "tavily", "BRAVE_API_KEY": "b"}, ["TAVILY_API_KEY"]),
        ({"ANTHROPIC_API_KEY": "a", "KYV_SEARCH_PROVIDER": "tavily", "TAVILY_API_KEY": "t"}, []),
    ],
)
def test_missing_keys(monkeypatch, env, missing):
    for name in ("ANTHROPIC_API_KEY", "BRAVE_API_KEY", "TAVILY_API_KEY", "KYV_SEARCH_PROVIDER"):
        monkeypatch.delenv(name, raising=False)
    for name, value in env.items():
        monkeypatch.setenv(name, value)
    assert missing_keys() == missing


def test_default_service_uses_the_real_pieces(monkeypatch, tmp_path):
    monkeypatch.setenv("KYV_RESEARCH_DB", str(tmp_path / "default.db"))
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key")
    service = service_module.ResearchService.default()
    agent = service.agent_factory()
    assert service.store.path == str(tmp_path / "default.db")
    assert agent.store is service.store and agent.effort == "high"
