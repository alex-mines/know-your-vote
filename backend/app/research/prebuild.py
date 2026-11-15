"""Prebuild research results for every contest (RESEARCH_SPEC.md section 10).

    cd backend && uv run --env-file .env python -m app.research.prebuild [--contest ID ...] [--force]
        [--jobs N] [--max-cost USD] [--dry-run]

1. Contests come from co-2026.json (KYV_CONTESTS_PATH overrides), or only the ones named with --contest.
2. A contest with a fresh result (current prompt version, within the TTL) is skipped unless --force.
3. Builds run `--jobs` at a time (default 3). Brave searches stay paced to 1 per second across all of them.
4. --max-cost stops starting new builds once the money spent plus an estimate for the builds still running
   would pass it. Builds already running always finish.
5. One failed build does not stop the others. Running the script again skips what is already fresh, so a
   rerun only retries what failed or was not reached.
6. --dry-run prints the plan and the estimated cost without calling any API or needing keys.

Exit codes: 0 when every contest is fresh or built, 1 when any build failed or was stopped by --max-cost,
2 for bad arguments, a missing or broken contest file, or missing API keys.
"""

import argparse
import asyncio
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass

from app.research.agent import AnthropicModel, ResearchAgent, ResearchError
from app.research.contests import ContestError, load_contests
from app.research.prompts import PROMPT_VERSION
from app.research.search import default_provider
from app.research.service import missing_keys
from app.research.store import CachingFetcher, ResearchStore

JOBS = 3
MAX_COST_USD = 25.0
ESTIMATE_USD = 1.10  # per build at high effort: $0.69 average and $1.03 highest in the live runs (Appendix D)

FRESH, BUILT, FAILED, NOT_STARTED = "fresh", "built", "failed", "not started"


@dataclass
class Row:
    contest_id: str
    status: str
    seconds: float = 0.0
    cost_usd: float = 0.0
    detail: str = ""


class Prebuilder:
    def __init__(
        self,
        *,
        store: ResearchStore,
        agent_factory: Callable[[], ResearchAgent],
        jobs: int = JOBS,
        max_cost: float = MAX_COST_USD,
        estimate: float = ESTIMATE_USD,
        out: Callable[[str], None] = print,
        clock: Callable[[], float] = time.monotonic,
    ):
        self.store = store
        self.agent_factory = agent_factory
        self.jobs = jobs
        self.max_cost = max_cost
        self.estimate = estimate
        self.out = out
        self.clock = clock
        self.spent = 0.0
        self.running = 0
        self.done = 0
        self.total = 0

    def pending(self, contests: list[dict], force: bool) -> tuple[list[dict], list[Row]]:
        """Contests that need a build, and rows for the ones that are already fresh."""
        todo, fresh = [], []
        for contest in contests:
            stored = None if force else self.store.get_fresh_result(contest["id"], PROMPT_VERSION)
            if stored is None:
                todo.append(contest)
            else:
                fresh.append(Row(contest["id"], FRESH, detail=f"built {stored.built_at[:16]}"))
        return todo, fresh

    async def run(self, contests: list[dict]) -> list[Row]:
        self.total = len(contests)
        queue: asyncio.Queue[dict] = asyncio.Queue()
        for contest in contests:
            queue.put_nowait(contest)
        rows: dict[str, Row] = {}

        async def worker() -> None:
            while not queue.empty():
                contest = queue.get_nowait()
                # Checked and reserved with no await in between, so workers cannot overshoot together.
                if self.spent + (self.running + 1) * self.estimate > self.max_cost:
                    rows[contest["id"]] = self._report(Row(contest["id"], NOT_STARTED, detail="--max-cost reached"))
                    continue
                self.running += 1
                try:
                    rows[contest["id"]] = self._report(await self._build(contest))
                finally:
                    self.running -= 1

        await asyncio.gather(*(worker() for _ in range(max(1, self.jobs))))
        return [rows[c["id"]] for c in contests]

    async def _build(self, contest: dict) -> Row:
        started = self.clock()
        mark = await asyncio.to_thread(self._last_rowid)
        try:
            outcome = await self.agent_factory().build(contest)
        except ResearchError as exc:
            row = Row(contest["id"], FAILED, detail=str(exc))
        except Exception as exc:  # the agent has already marked the run failed
            row = Row(contest["id"], FAILED, detail=f"{type(exc).__name__}: {exc}")
        else:
            run = await asyncio.to_thread(self.store.get_run, outcome.run_id)
            result, report = outcome.result, outcome.report
            balance = result["balance"]
            row = Row(
                contest["id"], BUILT, cost_usd=(run.cost_usd or 0.0) if run else 0.0,
                detail=(
                    f"{report.kept_claims}/{report.total_claims} claims, {len(result['sources'])} sources, "
                    f"balance L{balance['left']} C{balance['center']} R{balance['right']}"
                ),
            )
        if row.status == FAILED:
            row.cost_usd = await asyncio.to_thread(self._failed_cost, contest["id"], mark)
        row.seconds = self.clock() - started
        self.spent += row.cost_usd
        return row

    def _last_rowid(self) -> int:
        with self.store._conn() as conn:
            return conn.execute("SELECT COALESCE(MAX(rowid), 0) FROM runs").fetchone()[0]

    def _failed_cost(self, contest_id: str, after_rowid: int) -> float:
        """A failed build still spent money. The agent records it on the run row it started for this build
        (the only build run for this contest after `after_rowid`, since each contest is built once)."""
        with self.store._conn() as conn:
            row = conn.execute(
                "SELECT COALESCE(SUM(cost_usd), 0) FROM runs"
                " WHERE contest_id = ? AND kind = 'build' AND status = 'failed' AND rowid > ?",
                (contest_id, after_rowid),
            ).fetchone()
        return row[0]

    def _report(self, row: Row) -> Row:
        self.done += 1
        width = len(str(self.total))
        self.out(
            f"[{self.done:>{width}}/{self.total}] {row.contest_id:<40} {row.status:<11} "
            f"{row.seconds:>5.0f}s  ${row.cost_usd:>5.2f}  {row.detail}"
        )
        return row


def parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="python -m app.research.prebuild", description=__doc__.split("\n\n")[0])
    parser.add_argument("--contest", action="append", default=[], metavar="ID", help="only this contest (repeatable)")
    parser.add_argument("--force", action="store_true", help="rebuild even when a fresh result is stored")
    parser.add_argument("--jobs", type=int, default=JOBS, help=f"builds at a time (default {JOBS})")
    parser.add_argument(
        "--max-cost", type=float, default=MAX_COST_USD, metavar="USD",
        help=f"stop starting builds past this spend (default {MAX_COST_USD:.0f})",
    )
    parser.add_argument("--dry-run", action="store_true", help="print the plan and estimate, call nothing")
    args = parser.parse_args(argv)
    if args.jobs < 1:
        parser.error("--jobs must be 1 or more")
    if args.max_cost < 0:
        parser.error("--max-cost must be 0 or more")
    return args


def select(contests: dict[str, dict], wanted: list[str]) -> list[dict]:
    unknown = [cid for cid in wanted if cid not in contests]
    if unknown:
        raise ContestError("UNKNOWN_CONTEST", ", ".join(unknown))
    ids = list(dict.fromkeys(wanted)) if wanted else list(contests)
    return [contests[cid] for cid in ids]


def default_agent_factory(store: ResearchStore) -> Callable[[], ResearchAgent]:
    search = default_provider()

    def factory() -> ResearchAgent:
        return ResearchAgent(model_client=AnthropicModel(), store=store, search=search, fetcher=CachingFetcher(store))

    return factory


def main(
    argv: list[str] | None = None,
    *,
    store: ResearchStore | None = None,
    agent_factory: Callable[[], ResearchAgent] | None = None,
    contests: dict[str, dict] | None = None,
    keys_missing: Callable[[], list[str]] = missing_keys,
    out: Callable[[str], None] = print,
) -> int:
    args = parse_args(argv)
    try:
        chosen = select(contests if contests is not None else load_contests(), args.contest)
    except ContestError as exc:
        out(f"error: {exc}")
        return 2

    store = store or ResearchStore()
    builder = Prebuilder(
        store=store, agent_factory=agent_factory or (lambda: None), jobs=args.jobs, max_cost=args.max_cost, out=out
    )
    todo, fresh = builder.pending(chosen, args.force)
    out(
        f"{len(chosen)} contests, {len(fresh)} fresh, {len(todo)} to build "
        f"(prompt {PROMPT_VERSION}, store {store.path})"
    )
    if todo:
        out(f"estimated cost ${len(todo) * ESTIMATE_USD:.2f}, cap ${args.max_cost:.2f}, {args.jobs} at a time")
    if args.dry_run:
        for contest in todo:
            out(f"  would build {contest['id']}")
        return 0
    if not todo:
        return 0
    missing = keys_missing()
    if missing:
        out(f"error: set {', '.join(missing)} (for example in backend/.env and run with uv run --env-file .env)")
        return 2

    builder.agent_factory = agent_factory or default_agent_factory(store)
    started = time.monotonic()
    rows = asyncio.run(builder.run(todo))
    counts = {status: sum(r.status == status for r in rows) for status in (BUILT, FAILED, NOT_STARTED)}
    out(
        f"done in {time.monotonic() - started:.0f}s: {counts[BUILT]} built, {counts[FAILED]} failed, "
        f"{counts[NOT_STARTED]} not started, {len(fresh)} already fresh, spent ${builder.spent:.2f}"
    )
    for row in rows:
        if row.status != BUILT:
            out(f"  {row.status}: {row.contest_id}: {row.detail}")
    return 1 if counts[FAILED] or counts[NOT_STARTED] else 0


if __name__ == "__main__":
    sys.exit(main())
