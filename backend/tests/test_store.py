import asyncio
import sqlite3

import pytest

from app.research.fetch import FETCH_ERROR, FetchedPage, FetchError
from app.research.store import (
    PAGE_CACHE_SECONDS,
    CachingFetcher,
    ResearchStore,
    SingleFlight,
    StoreError,
)


class Clock:
    def __init__(self, now=1_800_000_000.0):
        self.now = now

    def __call__(self):
        return self.now

    def advance(self, seconds):
        self.now += seconds


def page(url="https://example.com/a", text="Amendment 81 would require notification.", **kwargs):
    fields = dict(
        url=url, final_url=url, domain="example.com", content_type="text/html", title="A81",
        outlet="Example", published_at="2026-09-29", text=text, retrieved_at="2026-11-12T00:00:00+00:00",
    )
    fields.update(kwargs)
    return FetchedPage(**fields)


@pytest.fixture
def clock():
    return Clock()


@pytest.fixture
def store(tmp_path, clock):
    return ResearchStore(tmp_path / "research.db", clock=clock)


# ---------------------------------------------------------------- schema


def test_creates_database_file_and_parent_directory(tmp_path, clock):
    path = tmp_path / "nested" / "dir" / "research.db"
    ResearchStore(path, clock=clock)
    assert path.exists()
    with sqlite3.connect(path) as conn:
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        assert {"pages", "runs", "sources", "results"} <= tables
        assert conn.execute("PRAGMA user_version").fetchone()[0] == 1


def test_reopening_keeps_data(tmp_path, clock):
    first = ResearchStore(tmp_path / "r.db", clock=clock)
    page_id = first.save_page(page())
    second = ResearchStore(tmp_path / "r.db", clock=clock)
    assert second.get_page(page_id).text == page().text


def test_unknown_schema_version_is_refused(tmp_path, clock):
    path = tmp_path / "r.db"
    with sqlite3.connect(path) as conn:
        conn.execute("PRAGMA user_version = 99")
    with pytest.raises(StoreError):
        ResearchStore(path, clock=clock)


def test_path_from_environment(tmp_path, monkeypatch, clock):
    monkeypatch.setenv("KYV_RESEARCH_DB", str(tmp_path / "from_env.db"))
    assert ResearchStore(clock=clock).path == str(tmp_path / "from_env.db")


def test_in_memory_store_works(clock):
    memory = ResearchStore(":memory:", clock=clock)
    page_id = memory.save_page(page())
    assert memory.get_page(page_id).title == "A81"


# ---------------------------------------------------------------- pages and the page cache


def test_page_round_trip(store):
    original = page(published_at=None)
    assert store.get_page(store.save_page(original)) == original
    assert store.get_page(9999) is None


def test_cached_page_within_24_hours(store, clock):
    page_id = store.save_page(page())
    clock.advance(PAGE_CACHE_SECONDS - 1)
    assert store.cached_page("https://example.com/a") == (page_id, page())


def test_cached_page_expires_after_24_hours(store, clock):
    store.save_page(page())
    clock.advance(PAGE_CACHE_SECONDS + 1)
    assert store.cached_page("https://example.com/a") is None


def test_cached_page_matches_exact_url_only(store):
    store.save_page(page())
    assert store.cached_page("https://example.com/a?x=1") is None
    assert store.cached_page("https://example.com/b") is None


def test_cached_page_returns_newest_snapshot(store, clock):
    store.save_page(page(text="old text"))
    clock.advance(60)
    newest = store.save_page(page(text="new text"))
    assert store.cached_page("https://example.com/a")[0] == newest


def test_saving_a_page_never_changes_older_snapshots(store, clock):
    old_id = store.save_page(page(text="Fiscal impact is $1 billion."))
    clock.advance(PAGE_CACHE_SECONDS + 1)
    store.save_page(page(text="Fiscal impact is $2 billion."))
    assert store.get_page(old_id).text == "Fiscal impact is $1 billion."


# ---------------------------------------------------------------- runs


def test_run_lifecycle(store, clock):
    run_id = store.start_run("build", "co-2026-amendment-81", "p1", "claude-opus-5-5")
    assert run_id.startswith("build-")
    run = store.get_run(run_id)
    assert (run.status, run.ended_at, run.tool_calls) == ("running", None, 0)
    clock.advance(30)
    store.finish_run(
        run_id, "succeeded", tool_calls=12, usage={"input_tokens": 1000, "output_tokens": 50},
        cost_usd=0.42, dropped=[{"claim": "c3", "reason": "quote not found"}],
    )
    run = store.get_run(run_id)
    assert run.status == "succeeded"
    assert run.tool_calls == 12
    assert run.usage == {"input_tokens": 1000, "output_tokens": 50}
    assert run.cost_usd == 0.42
    assert run.dropped == [{"claim": "c3", "reason": "quote not found"}]
    assert run.ended_at > run.started_at


def test_failed_run_records_error(store):
    run_id = store.start_run("build", "co-2026-us-senate", "p1", "m")
    store.finish_run(run_id, "failed", error="RESEARCH_FAILED")
    assert (store.get_run(run_id).status, store.get_run(run_id).error) == ("failed", "RESEARCH_FAILED")


def test_run_can_only_finish_once(store):
    run_id = store.start_run("chat", "co-2026-us-senate", "p1", "m")
    store.finish_run(run_id, "succeeded")
    with pytest.raises(StoreError):
        store.finish_run(run_id, "failed")
    with pytest.raises(StoreError):
        store.finish_run("build-missing", "failed")


def test_invalid_run_kind_is_rejected(store):
    with pytest.raises(sqlite3.IntegrityError):
        store.start_run("summary", "co-2026-us-senate", "p1", "m")


def test_runs_table_has_no_column_for_user_questions(store):
    with sqlite3.connect(store.path) as conn:
        columns = {r[1] for r in conn.execute("PRAGMA table_info(runs)")}
    assert not columns & {"question", "thread", "profile", "message", "user_text"}


# ---------------------------------------------------------------- sources


def test_sources_are_numbered_per_run_and_deduplicated(store):
    run_a = store.start_run("build", "co-2026-amendment-81", "p1", "m")
    run_b = store.start_run("build", "co-2026-amendment-87", "p1", "m")
    first, second = store.save_page(page()), store.save_page(page(url="https://example.com/b"))
    assert store.register_source(run_a, first) == "s1"
    assert store.register_source(run_a, second) == "s2"
    assert store.register_source(run_a, first) == "s1"
    assert store.register_source(run_b, second) == "s1"
    assert [s.source_id for s in store.sources_for_run(run_a)] == ["s1", "s2"]


def test_get_source_returns_the_snapshot_text(store):
    run_id = store.start_run("build", "co-2026-amendment-81", "p1", "m")
    source_id = store.register_source(run_id, store.save_page(page()))
    stored = store.get_source(run_id, source_id)
    assert stored.page.text == page().text
    assert store.get_source(run_id, "s99") is None
    assert store.get_source("build-other", source_id) is None


def test_registering_a_missing_page_or_run_fails(store):
    run_id = store.start_run("build", "co-2026-amendment-81", "p1", "m")
    with pytest.raises(sqlite3.IntegrityError):
        store.register_source(run_id, 12345)
    with pytest.raises(sqlite3.IntegrityError):
        store.register_source("build-missing", store.save_page(page()))


def test_chat_run_continues_the_build_numbering(store):
    build = store.start_run("build", "co-2026-amendment-81", "p1", "m")
    for url in ("https://example.com/a", "https://example.com/b"):
        store.register_source(build, store.save_page(page(url=url)))
    chat = store.start_run("chat", "co-2026-amendment-81", "p1", "m")
    assert store.copy_sources(build, chat) == ["s1", "s2"]
    assert store.register_source(chat, store.save_page(page(url="https://example.com/new"))) == "s3"
    assert [s.page.url for s in store.sources_for_run(chat)][:2] == [s.page.url for s in store.sources_for_run(build)]


# ---------------------------------------------------------------- results


def build_with_result(store, contest="co-2026-amendment-81", prompt="p1", result=None):
    run_id = store.start_run("build", contest, prompt, "claude-opus-5-5")
    return store.save_result(contest, run_id, prompt, "claude-opus-5-5", result or {"contest_id": contest})


def test_result_round_trip(store):
    saved = build_with_result(store, result={"contest_id": "co-2026-amendment-81", "gaps": [{"about": "x"}]})
    loaded = store.get_result("co-2026-amendment-81")
    assert loaded == saved
    assert loaded.result["gaps"] == [{"about": "x"}]
    assert store.get_result("co-2026-governor") is None


def test_result_must_come_from_a_build_of_the_same_contest(store):
    other = store.start_run("build", "co-2026-amendment-87", "p1", "m")
    chat = store.start_run("chat", "co-2026-amendment-81", "p1", "m")
    with pytest.raises(StoreError):
        store.save_result("co-2026-amendment-81", other, "p1", "m", {})
    with pytest.raises(StoreError):
        store.save_result("co-2026-amendment-81", chat, "p1", "m", {})
    with pytest.raises(StoreError):
        store.save_result("co-2026-amendment-81", "build-missing", "p1", "m", {})


def test_rebuild_adds_a_row_and_keeps_the_old_one(store, clock):
    old = build_with_result(store, result={"v": 1})
    clock.advance(60)
    new = build_with_result(store, result={"v": 2})
    assert store.get_result("co-2026-amendment-81").result == {"v": 2}
    with sqlite3.connect(store.path) as conn:
        rows = conn.execute("SELECT run_id FROM results ORDER BY built_ts").fetchall()
    assert [r[0] for r in rows] == [old.run_id, new.run_id]


def test_fresh_result_within_ttl(store, clock):
    saved = build_with_result(store)
    clock.advance(13 * 86400)
    assert store.get_fresh_result("co-2026-amendment-81", "p1", ttl_days=14) == saved


def test_result_older_than_ttl_is_not_fresh_but_still_readable(store, clock):
    build_with_result(store)
    clock.advance(15 * 86400)
    assert store.get_fresh_result("co-2026-amendment-81", "p1", ttl_days=14) is None
    assert store.get_result("co-2026-amendment-81") is not None


def test_result_from_another_prompt_version_is_not_fresh(store):
    build_with_result(store, prompt="p1")
    assert store.get_fresh_result("co-2026-amendment-81", "p2", ttl_days=14) is None


def test_ttl_from_environment(store, clock, monkeypatch):
    build_with_result(store)
    clock.advance(2 * 86400)
    monkeypatch.setenv("KYV_RESEARCH_TTL_DAYS", "1")
    assert store.get_fresh_result("co-2026-amendment-81", "p1") is None
    monkeypatch.setenv("KYV_RESEARCH_TTL_DAYS", "3")
    assert store.get_fresh_result("co-2026-amendment-81", "p1") is not None


# ---------------------------------------------------------------- concurrency


def test_concurrent_writers_from_threads(store):
    run_id = store.start_run("build", "co-2026-amendment-81", "p1", "m")
    page_ids = [store.save_page(page(url=f"https://example.com/{i}")) for i in range(20)]

    async def register_all():
        return await asyncio.gather(*(asyncio.to_thread(store.register_source, run_id, pid) for pid in page_ids))

    source_ids = asyncio.run(register_all())
    assert sorted(source_ids, key=lambda s: int(s[1:])) == [f"s{i}" for i in range(1, 21)]


async def test_single_flight_shares_one_task():
    flight, calls = SingleFlight(), []

    async def build():
        calls.append(1)
        await asyncio.sleep(0.01)
        return "result"

    results = await asyncio.gather(*(flight.run("co-2026-amendment-81", build) for _ in range(5)))
    assert results == ["result"] * 5
    assert calls == [1]
    assert not flight.running("co-2026-amendment-81")


async def test_single_flight_keys_are_independent():
    flight, calls = SingleFlight(), []

    async def build(key):
        calls.append(key)
        await asyncio.sleep(0.01)
        return key

    results = await asyncio.gather(flight.run("a", lambda: build("a")), flight.run("b", lambda: build("b")))
    assert results == ["a", "b"] and sorted(calls) == ["a", "b"]


async def test_single_flight_failure_reaches_every_caller_and_allows_retry():
    flight, calls = SingleFlight(), []

    async def failing():
        calls.append("fail")
        await asyncio.sleep(0.01)
        raise RuntimeError("boom")

    outcomes = await asyncio.gather(*(flight.run("k", failing) for _ in range(3)), return_exceptions=True)
    assert all(isinstance(o, RuntimeError) for o in outcomes)
    assert calls == ["fail"]

    async def succeeding():
        return "ok"

    assert await flight.run("k", succeeding) == "ok"


async def test_single_flight_one_caller_timing_out_does_not_cancel_the_build():
    flight = SingleFlight()
    started, finished = asyncio.Event(), []

    async def build():
        started.set()
        await asyncio.sleep(0.05)
        finished.append(True)
        return "done"

    impatient = asyncio.create_task(asyncio.wait_for(flight.run("k", build), timeout=0.01))
    await started.wait()
    patient = await flight.run("k", build)
    with pytest.raises(TimeoutError):
        await impatient
    assert patient == "done" and finished == [True]


# ---------------------------------------------------------------- caching fetcher


class FakeFetcher:
    def __init__(self, fail=False):
        self.calls = []
        self.fail = fail

    async def fetch(self, url):
        self.calls.append(url)
        await asyncio.sleep(0.01)
        if self.fail:
            raise FetchError(FETCH_ERROR, "HTTP 500")
        return page(url=url)


async def test_caching_fetcher_fetches_once_then_serves_cache(store):
    fake = FakeFetcher()
    cache = CachingFetcher(store, fetcher=fake)
    first_id, first = await cache.fetch("https://example.com/a")
    second_id, second = await cache.fetch(" https://example.com/a ")
    assert fake.calls == ["https://example.com/a"]
    assert (first_id, first) == (second_id, second)


async def test_caching_fetcher_refetches_after_expiry(store, clock):
    fake = FakeFetcher()
    cache = CachingFetcher(store, fetcher=fake)
    first_id, _ = await cache.fetch("https://example.com/a")
    clock.advance(PAGE_CACHE_SECONDS + 1)
    second_id, _ = await cache.fetch("https://example.com/a")
    assert len(fake.calls) == 2 and second_id != first_id
    assert store.get_page(first_id) is not None


async def test_caching_fetcher_concurrent_requests_share_one_download(store):
    fake = FakeFetcher()
    cache = CachingFetcher(store, fetcher=fake)
    results = await asyncio.gather(*(cache.fetch("https://example.com/a") for _ in range(4)))
    assert fake.calls == ["https://example.com/a"]
    assert len({page_id for page_id, _ in results}) == 1


async def test_caching_fetcher_does_not_cache_failures(store):
    failing = FakeFetcher(fail=True)
    cache = CachingFetcher(store, fetcher=failing)
    for _ in range(2):
        with pytest.raises(FetchError):
            await cache.fetch("https://example.com/a")
    assert len(failing.calls) == 2
    assert store.cached_page("https://example.com/a") is None


def test_many_threads_open_and_close_connections_without_hanging(tmp_path):
    """SQLite 3.51.0 can deadlock when one thread opens a database while another closes one. Before
    CONNECTION_LOCK, 16 threads hung this store within seconds (2026-12-05). The threads work for a fixed time, not
    a fixed count, so a slow disk (Windows) only does fewer operations; the test fails only if they stop making
    progress."""
    import threading
    import time

    store = ResearchStore(tmp_path / "research.db")
    run_id = store.start_run("build", "co-2026-amendment-81", "v", "m")
    errors: list[BaseException] = []
    done = [0] * 16
    stop_at = time.monotonic() + 4

    def work(n: int) -> None:
        try:
            while time.monotonic() < stop_at:
                page_id = store.save_page(page(url=f"https://example.com/{n}/{done[n]}"))
                store.register_source(run_id, page_id)
                store.get_page(page_id)
                done[n] += 1
        except BaseException as exc:  # reported below; a thread's exception would otherwise be lost
            errors.append(exc)

    threads = [threading.Thread(target=work, args=(n,), daemon=True) for n in range(16)]
    for thread in threads:
        thread.start()
    last, last_change = -1, time.monotonic()
    while any(thread.is_alive() for thread in threads):
        if sum(done) != last:
            last, last_change = sum(done), time.monotonic()
        assert time.monotonic() - last_change < 15, f"store operations hung after {last} operations"
        time.sleep(0.1)
    assert errors == []
    assert sum(done) > 0
    assert len(store.sources_for_run(run_id)) == sum(done)
