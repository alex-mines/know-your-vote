import asyncio
import time
from types import SimpleNamespace

import pytest

from app.research import prebuild
from app.research.agent import MODEL_ERROR, ResearchError
from app.research.prebuild import BUILT, FAILED, NOT_STARTED, Prebuilder, main
from app.research.prompts import PROMPT_VERSION
from app.research.store import ResearchStore
from tests.test_research_api import result_for

IDS = ["co-2026-amendment-87", "co-2026-amendment-84", "co-2026-proposition-134"]
CONTESTS = {cid: {"id": cid, "type": "measure", "title": cid} for cid in IDS}


class FakeAgent:
    """Records a run with a cost like a real build: succeeds and stores a result, or fails after spending."""

    def __init__(self, store, log, *, fail=(), cost=1.0, gate=None, active=None):
        self.store, self.log, self.fail, self.cost, self.gate, self.active = store, log, fail, cost, gate, active

    async def build(self, contest):
        cid = contest["id"]
        self.log.append(cid)
        run_id = self.store.start_run("build", cid, PROMPT_VERSION, "claude-opus-5-5")
        if self.active is not None:
            self.active["now"] += 1
            self.active["max"] = max(self.active["max"], self.active["now"])
        try:
            if self.gate is not None:
                await self.gate.wait()
            await asyncio.sleep(0)
        finally:
            if self.active is not None:
                self.active["now"] -= 1
        if cid in self.fail:
            self.store.finish_run(run_id, "failed", cost_usd=self.cost / 2, error="MODEL_ERROR: HTTP 529")
            raise ResearchError(MODEL_ERROR, "HTTP 529")
        result = result_for(cid)
        self.store.save_result(cid, run_id, PROMPT_VERSION, "claude-opus-5-5", result)
        self.store.finish_run(run_id, "succeeded", cost_usd=self.cost)
        return SimpleNamespace(run_id=run_id, result=result, report=SimpleNamespace(kept_claims=1, total_claims=1))


@pytest.fixture
def store(tmp_path):
    return ResearchStore(tmp_path / "research.db")


def run_main(store, argv, *, fail=(), cost=1.0, keys=(), contests=CONTESTS):
    log, lines = [], []
    code = main(
        argv, store=store, agent_factory=lambda: FakeAgent(store, log, fail=fail, cost=cost),
        contests=contests, keys_missing=lambda: list(keys), out=lines.append,
    )
    return code, log, "\n".join(lines)


async def until(condition, timeout=2.0):
    deadline = time.monotonic() + timeout
    while not condition():
        assert time.monotonic() < deadline, "timed out"
        await asyncio.sleep(0.01)


def store_fresh(store, cid):
    run_id = store.start_run("build", cid, PROMPT_VERSION, "claude-opus-5-5")
    store.save_result(cid, run_id, PROMPT_VERSION, "claude-opus-5-5", result_for(cid))
    store.finish_run(run_id, "succeeded")


# ---------------------------------------------------------------- selection


def test_builds_everything_missing_and_skips_fresh(store):
    store_fresh(store, IDS[0])
    code, log, out = run_main(store, [])
    assert code == 0
    assert sorted(log) == sorted(IDS[1:])
    assert "3 contests, 1 fresh, 2 to build" in out
    assert "2 built, 0 failed, 0 not started, 1 already fresh, spent $2.00" in out
    assert all(store.get_fresh_result(cid, PROMPT_VERSION) for cid in IDS)


def test_rerun_builds_nothing_and_needs_no_keys(store):
    for cid in IDS:
        store_fresh(store, cid)
    code, log, out = run_main(store, [], keys=["ANTHROPIC_API_KEY"])
    assert (code, log) == (0, [])
    assert "0 to build" in out


def test_stale_prompt_version_is_rebuilt(store):
    run_id = store.start_run("build", IDS[0], "research-old", "claude-opus-5-5")
    store.save_result(IDS[0], run_id, "research-old", "claude-opus-5-5", result_for(IDS[0]))
    store.finish_run(run_id, "succeeded")
    code, log, _ = run_main(store, ["--contest", IDS[0]])
    assert (code, log) == (0, [IDS[0]])


def test_force_rebuilds_fresh(store):
    store_fresh(store, IDS[0])
    code, log, _ = run_main(store, ["--contest", IDS[0], "--force"])
    assert (code, log) == (0, [IDS[0]])


def test_contest_filter_keeps_order_and_dedupes(store):
    code, log, out = run_main(store, ["--contest", IDS[2], "--contest", IDS[0], "--contest", IDS[2], "--jobs", "1"])
    assert (code, log) == (0, [IDS[2], IDS[0]])
    assert "2 contests" in out


def test_unknown_contest_is_an_error(store):
    code, log, out = run_main(store, ["--contest", "co-2026-nothing"])
    assert (code, log) == (2, [])
    assert "UNKNOWN_CONTEST: co-2026-nothing" in out


def test_broken_contest_file_is_an_error(store, tmp_path, monkeypatch):
    monkeypatch.setenv("KYV_CONTESTS_PATH", str(tmp_path / "missing.json"))
    prebuild.load_contests.cache_clear()
    try:
        code = main([], store=store, agent_factory=lambda: None, keys_missing=lambda: [], out=lambda _: None)
    finally:
        prebuild.load_contests.cache_clear()
    assert code == 2


# ---------------------------------------------------------------- keys and dry run


def test_missing_keys_stop_before_any_build(store):
    code, log, out = run_main(store, [], keys=["ANTHROPIC_API_KEY", "BRAVE_API_KEY"])
    assert (code, log) == (2, [])
    assert "set ANTHROPIC_API_KEY, BRAVE_API_KEY" in out


def test_dry_run_calls_nothing(store):
    store_fresh(store, IDS[0])
    code, log, out = run_main(store, ["--dry-run"], keys=["ANTHROPIC_API_KEY"])
    assert (code, log) == (0, [])
    assert f"would build {IDS[1]}" in out and f"would build {IDS[0]}" not in out
    assert "estimated cost $2.20" in out


# ---------------------------------------------------------------- failures and cost


def test_one_failure_does_not_stop_the_others(store):
    code, log, out = run_main(store, ["--jobs", "1"], fail={IDS[1]})
    assert code == 1
    assert log == IDS
    assert "2 built, 1 failed" in out
    assert f"failed: {IDS[1]}: MODEL_ERROR: HTTP 529" in out
    assert "spent $2.50" in out  # the failed build's $0.50 counts
    assert store.get_fresh_result(IDS[1], PROMPT_VERSION) is None


def test_failed_cost_ignores_earlier_failed_runs(store):
    old = store.start_run("build", IDS[0], PROMPT_VERSION, "claude-opus-5-5")
    store.finish_run(old, "failed", cost_usd=9.0)
    code, _, out = run_main(store, ["--contest", IDS[0]], fail={IDS[0]})
    assert code == 1 and "spent $0.50" in out


def test_max_cost_stops_starting_builds(store):
    # estimate 1.10: first 0 + 1.10, second 1.00 + 1.10 fit under 2.50; third 2.00 + 1.10 does not
    code, log, out = run_main(store, ["--jobs", "1", "--max-cost", "2.5"])
    assert code == 1
    assert log == IDS[:2]
    assert "2 built, 0 failed, 1 not started" in out
    assert f"not started: {IDS[2]}: --max-cost reached" in out


def test_max_cost_zero_builds_nothing(store):
    code, log, _ = run_main(store, ["--max-cost", "0"])
    assert (code, log) == (1, [])


# ---------------------------------------------------------------- concurrency


async def test_jobs_limit_concurrent_builds(store):
    log, active, gate = [], {"now": 0, "max": 0}, asyncio.Event()
    builder = Prebuilder(
        store=store, agent_factory=lambda: FakeAgent(store, log, gate=gate, active=active), jobs=2, out=lambda _: None
    )
    task = asyncio.create_task(builder.run(list(CONTESTS.values())))
    await until(lambda: active["now"] == 2)
    await asyncio.sleep(0.05)
    assert active == {"now": 2, "max": 2}
    gate.set()
    rows = await asyncio.wait_for(task, 2)
    assert [r.status for r in rows] == [BUILT] * 3 and active["max"] == 2


async def test_running_builds_reserve_the_estimate(store):
    # three workers start at once: 0 + 1 * 1.10 and 0 + 2 * 1.10 fit under 2.20, a third reservation does not
    log, gate = [], asyncio.Event()
    builder = Prebuilder(
        store=store, agent_factory=lambda: FakeAgent(store, log, gate=gate), jobs=3, max_cost=2.2, estimate=1.1,
        out=lambda _: None,
    )
    task = asyncio.create_task(builder.run(list(CONTESTS.values())))
    await until(lambda: len(log) == 2)
    await asyncio.sleep(0.05)
    gate.set()
    rows = await asyncio.wait_for(task, 2)
    assert [r.status for r in rows] == [BUILT, BUILT, NOT_STARTED]
    assert len(log) == 2


async def test_unexpected_exception_is_a_failed_row(store):
    class Broken:
        async def build(self, contest):
            raise RuntimeError("boom")

    builder = Prebuilder(store=store, agent_factory=Broken, jobs=1, out=lambda _: None)
    rows = await builder.run([CONTESTS[IDS[0]]])
    assert rows[0].status == FAILED and rows[0].detail == "RuntimeError: boom"


@pytest.mark.parametrize("argv", [["--jobs", "0"], ["--max-cost", "-1"]])
def test_bad_arguments(argv):
    with pytest.raises(SystemExit) as err:
        prebuild.parse_args(argv)
    assert err.value.code == 2
