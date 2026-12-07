"""SQLite store for the research agent (RESEARCH_SPEC.md section 10).

Tables:
  pages    every fetched page with its full text. Rows are never updated, so a source snapshot cited by an
           old result stays exactly as it was when its quotes were verified. Also serves the 24-hour page cache.
  runs     one row per research build or chat answer: status, timing, tool calls, token usage, cost.
           Chat runs never store the user's question.
  sources  the s1, s2, ... IDs a run hands to the model, each pointing at one page.
  results  stored ResearchResult JSON per contest. Never updated: a rebuild adds a new row.
"""

import asyncio
import hashlib
import json
import os
import sqlite3
import threading
import time
import uuid
from collections.abc import Awaitable, Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal, TypeVar

from app.research.fetch import FetchedPage, SafeFetcher

SCHEMA_VERSION = 1
DEFAULT_DB_PATH = Path(__file__).resolve().parents[2] / "data" / "research.db"
PAGE_CACHE_SECONDS = 24 * 60 * 60
DEFAULT_TTL_DAYS = 14

# Opening and closing SQLite connections, one thread at a time across the process. SQLite 3.51.0's unix file
# layer can deadlock when one thread opens a database (findReusableFd) while another closes one
# (sqlite3WalClose): each waits on a lock the other holds. It hung three prebuild builds and two single-agent
# evaluation runs (2026-12-05), and 16 threads using one store hung it within seconds. Queries and
# transactions still run in parallel; only connect and close wait for each other.
CONNECTION_LOCK = threading.Lock()

RunKind = Literal["build", "chat"]
RunStatus = Literal["running", "succeeded", "failed"]

T = TypeVar("T")

SCHEMA = """
CREATE TABLE IF NOT EXISTS pages (
    page_id       INTEGER PRIMARY KEY AUTOINCREMENT,
    url           TEXT NOT NULL,
    final_url     TEXT NOT NULL,
    domain        TEXT NOT NULL,
    content_type  TEXT NOT NULL,
    title         TEXT NOT NULL,
    outlet        TEXT NOT NULL,
    published_at  TEXT,
    retrieved_at  TEXT NOT NULL,
    fetched_ts    REAL NOT NULL,
    text          TEXT NOT NULL,
    text_sha256   TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS pages_by_url ON pages (url, fetched_ts);

CREATE TABLE IF NOT EXISTS runs (
    run_id        TEXT PRIMARY KEY,
    kind          TEXT NOT NULL CHECK (kind IN ('build', 'chat')),
    contest_id    TEXT NOT NULL,
    status        TEXT NOT NULL CHECK (status IN ('running', 'succeeded', 'failed')),
    started_at    TEXT NOT NULL,
    ended_at      TEXT,
    prompt_version TEXT NOT NULL,
    model         TEXT NOT NULL,
    tool_calls    INTEGER NOT NULL DEFAULT 0,
    usage_json    TEXT NOT NULL DEFAULT '{}',
    cost_usd      REAL,
    dropped_json  TEXT NOT NULL DEFAULT '[]',
    error         TEXT
);
CREATE INDEX IF NOT EXISTS runs_by_contest ON runs (contest_id, started_at);

CREATE TABLE IF NOT EXISTS sources (
    run_id        TEXT NOT NULL REFERENCES runs (run_id),
    source_id     TEXT NOT NULL,
    seq           INTEGER NOT NULL,
    page_id       INTEGER NOT NULL REFERENCES pages (page_id),
    PRIMARY KEY (run_id, source_id),
    UNIQUE (run_id, page_id),
    UNIQUE (run_id, seq)
);

CREATE TABLE IF NOT EXISTS results (
    result_id     INTEGER PRIMARY KEY AUTOINCREMENT,
    contest_id    TEXT NOT NULL,
    run_id        TEXT NOT NULL REFERENCES runs (run_id),
    built_at      TEXT NOT NULL,
    built_ts      REAL NOT NULL,
    prompt_version TEXT NOT NULL,
    model         TEXT NOT NULL,
    result_json   TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS results_by_contest ON results (contest_id, built_ts);
"""


class StoreError(Exception):
    pass


@dataclass(frozen=True)
class StoredResult:
    contest_id: str
    run_id: str
    built_at: str
    prompt_version: str
    model: str
    result: dict


@dataclass(frozen=True)
class StoredSource:
    run_id: str
    source_id: str
    page_id: int
    page: FetchedPage


@dataclass(frozen=True)
class Run:
    run_id: str
    kind: RunKind
    contest_id: str
    status: RunStatus
    started_at: str
    ended_at: str | None
    prompt_version: str
    model: str
    tool_calls: int
    usage: dict
    cost_usd: float | None
    dropped: list
    error: str | None


def _iso(ts: float) -> str:
    return datetime.fromtimestamp(ts, timezone.utc).isoformat()


def default_db_path() -> Path:
    return Path(os.environ.get("KYV_RESEARCH_DB", str(DEFAULT_DB_PATH)))


class ResearchStore:
    def __init__(self, path: str | Path | None = None, clock: Callable[[], float] = time.time):
        self.path = str(path if path is not None else default_db_path())
        self._clock = clock
        self._write_lock = threading.Lock()
        if self.path != ":memory:":
            Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        self._memory_conn = self._open() if self.path == ":memory:" else None
        self._init_schema()

    # ------------------------------------------------------------ connections

    def _open(self) -> sqlite3.Connection:
        with CONNECTION_LOCK:
            conn = sqlite3.connect(self.path, timeout=10, check_same_thread=False, isolation_level=None)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        if self.path != ":memory:":
            conn.execute("PRAGMA journal_mode = WAL")
        return conn

    @contextmanager
    def _conn(self) -> Iterator[sqlite3.Connection]:
        if self._memory_conn is not None:
            yield self._memory_conn
            return
        conn = self._open()
        try:
            yield conn
        finally:
            with CONNECTION_LOCK:
                conn.close()

    @contextmanager
    def _write(self) -> Iterator[sqlite3.Connection]:
        """One write transaction at a time in this process; SQLite serializes across processes."""
        with self._write_lock, self._conn() as conn:
            conn.execute("BEGIN IMMEDIATE")
            try:
                yield conn
            except BaseException:
                conn.execute("ROLLBACK")
                raise
            conn.execute("COMMIT")

    def _init_schema(self) -> None:
        with self._write() as conn:
            version = conn.execute("PRAGMA user_version").fetchone()[0]
            if version not in (0, SCHEMA_VERSION):
                raise StoreError(f"research.db schema version {version}, expected {SCHEMA_VERSION}")
            # executescript() would commit the open transaction, so run the statements one by one.
            for statement in SCHEMA.split(";"):
                if statement.strip():
                    conn.execute(statement)
            conn.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")

    # ------------------------------------------------------------ pages

    def save_page(self, page: FetchedPage) -> int:
        digest = hashlib.sha256(page.text.encode("utf-8")).hexdigest()
        with self._write() as conn:
            cursor = conn.execute(
                "INSERT INTO pages (url, final_url, domain, content_type, title, outlet, published_at,"
                " retrieved_at, fetched_ts, text, text_sha256) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                (
                    page.url, page.final_url, page.domain, page.content_type, page.title, page.outlet,
                    page.published_at, page.retrieved_at, self._clock(), page.text, digest,
                ),
            )
            return int(cursor.lastrowid)

    def get_page(self, page_id: int) -> FetchedPage | None:
        with self._conn() as conn:
            row = conn.execute("SELECT * FROM pages WHERE page_id = ?", (page_id,)).fetchone()
        return _page_from_row(row) if row else None

    def cached_page(self, url: str, max_age_seconds: float = PAGE_CACHE_SECONDS) -> tuple[int, FetchedPage] | None:
        """Newest snapshot of exactly this URL fetched within max_age_seconds."""
        oldest = self._clock() - max_age_seconds
        with self._conn() as conn:
            row = conn.execute(
                "SELECT * FROM pages WHERE url = ? AND fetched_ts >= ? ORDER BY fetched_ts DESC, page_id DESC LIMIT 1",
                (url, oldest),
            ).fetchone()
        return (int(row["page_id"]), _page_from_row(row)) if row else None

    # ------------------------------------------------------------ runs

    def start_run(self, kind: RunKind, contest_id: str, prompt_version: str, model: str) -> str:
        run_id = f"{kind}-{uuid.uuid4().hex[:12]}"
        with self._write() as conn:
            conn.execute(
                "INSERT INTO runs (run_id, kind, contest_id, status, started_at, prompt_version, model)"
                " VALUES (?,?,?,?,?,?,?)",
                (run_id, kind, contest_id, "running", _iso(self._clock()), prompt_version, model),
            )
        return run_id

    def finish_run(
        self,
        run_id: str,
        status: Literal["succeeded", "failed"],
        tool_calls: int = 0,
        usage: dict | None = None,
        cost_usd: float | None = None,
        dropped: list | None = None,
        error: str | None = None,
    ) -> None:
        with self._write() as conn:
            updated = conn.execute(
                "UPDATE runs SET status=?, ended_at=?, tool_calls=?, usage_json=?, cost_usd=?, dropped_json=?, error=?"
                " WHERE run_id=? AND status='running'",
                (
                    status, _iso(self._clock()), tool_calls, json.dumps(usage or {}, sort_keys=True),
                    cost_usd, json.dumps(dropped or []), error, run_id,
                ),
            ).rowcount
        if updated != 1:
            raise StoreError(f"run {run_id} is not running")

    def get_run(self, run_id: str) -> Run | None:
        with self._conn() as conn:
            row = conn.execute("SELECT * FROM runs WHERE run_id = ?", (run_id,)).fetchone()
        if not row:
            return None
        return Run(
            run_id=row["run_id"], kind=row["kind"], contest_id=row["contest_id"], status=row["status"],
            started_at=row["started_at"], ended_at=row["ended_at"], prompt_version=row["prompt_version"],
            model=row["model"], tool_calls=row["tool_calls"], usage=json.loads(row["usage_json"]),
            cost_usd=row["cost_usd"], dropped=json.loads(row["dropped_json"]), error=row["error"],
        )

    def latest_run(self, kind: RunKind, contest_id: str) -> Run | None:
        """The most recently started run of this kind for the contest (the evaluation reads a chat run's cost)."""
        with self._conn() as conn:
            row = conn.execute(
                "SELECT run_id FROM runs WHERE kind = ? AND contest_id = ? ORDER BY rowid DESC LIMIT 1", (kind, contest_id)
            ).fetchone()
        return self.get_run(row["run_id"]) if row else None

    # ------------------------------------------------------------ sources

    def register_source(self, run_id: str, page_id: int) -> str:
        """The run's source ID for this page: the existing one, or the next s1, s2, ..."""
        with self._write() as conn:
            existing = conn.execute(
                "SELECT source_id FROM sources WHERE run_id = ? AND page_id = ?", (run_id, page_id)
            ).fetchone()
            if existing:
                return existing["source_id"]
            seq = conn.execute("SELECT COALESCE(MAX(seq), 0) + 1 FROM sources WHERE run_id = ?", (run_id,)).fetchone()[0]
            source_id = f"s{seq}"
            conn.execute(
                "INSERT INTO sources (run_id, source_id, seq, page_id) VALUES (?,?,?,?)",
                (run_id, source_id, seq, page_id),
            )
            return source_id

    def copy_sources(self, from_run: str, to_run: str) -> list[str]:
        """Give a chat run the same s1..sN as the build it answers from, so new sources continue the numbering."""
        copied = []
        for source in self.sources_for_run(from_run):
            copied.append(self.register_source(to_run, source.page_id))
        return copied

    def get_source(self, run_id: str, source_id: str) -> StoredSource | None:
        with self._conn() as conn:
            row = conn.execute(
                "SELECT s.run_id, s.source_id, s.page_id, p.* FROM sources s JOIN pages p USING (page_id)"
                " WHERE s.run_id = ? AND s.source_id = ?",
                (run_id, source_id),
            ).fetchone()
        return StoredSource(row["run_id"], row["source_id"], row["page_id"], _page_from_row(row)) if row else None

    def sources_for_run(self, run_id: str) -> list[StoredSource]:
        with self._conn() as conn:
            rows = conn.execute(
                "SELECT s.run_id, s.source_id, s.page_id, p.* FROM sources s JOIN pages p USING (page_id)"
                " WHERE s.run_id = ? ORDER BY s.seq",
                (run_id,),
            ).fetchall()
        return [StoredSource(r["run_id"], r["source_id"], r["page_id"], _page_from_row(r)) for r in rows]

    # ------------------------------------------------------------ results

    def save_result(self, contest_id: str, run_id: str, prompt_version: str, model: str, result: dict) -> StoredResult:
        now = self._clock()
        built_at = _iso(now)
        with self._write() as conn:
            run = conn.execute("SELECT contest_id, kind FROM runs WHERE run_id = ?", (run_id,)).fetchone()
            if not run or run["kind"] != "build" or run["contest_id"] != contest_id:
                raise StoreError(f"run {run_id} is not a build of {contest_id}")
            conn.execute(
                "INSERT INTO results (contest_id, run_id, built_at, built_ts, prompt_version, model, result_json)"
                " VALUES (?,?,?,?,?,?,?)",
                (contest_id, run_id, built_at, now, prompt_version, model, json.dumps(result, sort_keys=True)),
            )
        return StoredResult(contest_id, run_id, built_at, prompt_version, model, result)

    def get_result(self, contest_id: str) -> StoredResult | None:
        """Newest stored result for the contest, fresh or not. The comparison agent reads this."""
        return self._latest_result("contest_id = ?", (contest_id,))

    def get_fresh_result(
        self, contest_id: str, prompt_version: str, ttl_days: float | None = None
    ) -> StoredResult | None:
        """Newest result built with this prompt version within the TTL (KYV_RESEARCH_TTL_DAYS, default 14)."""
        if ttl_days is None:
            ttl_days = float(os.environ.get("KYV_RESEARCH_TTL_DAYS", DEFAULT_TTL_DAYS))
        oldest = self._clock() - ttl_days * 86400
        return self._latest_result(
            "contest_id = ? AND prompt_version = ? AND built_ts >= ?", (contest_id, prompt_version, oldest)
        )

    def _latest_result(self, where: str, params: tuple) -> StoredResult | None:
        with self._conn() as conn:
            row = conn.execute(
                f"SELECT * FROM results WHERE {where} ORDER BY built_ts DESC, result_id DESC LIMIT 1", params
            ).fetchone()
        if not row:
            return None
        return StoredResult(
            row["contest_id"], row["run_id"], row["built_at"], row["prompt_version"], row["model"],
            json.loads(row["result_json"]),
        )


def _page_from_row(row: sqlite3.Row) -> FetchedPage:
    return FetchedPage(
        url=row["url"], final_url=row["final_url"], domain=row["domain"], content_type=row["content_type"],
        title=row["title"], outlet=row["outlet"], published_at=row["published_at"], text=row["text"],
        retrieved_at=row["retrieved_at"],
    )


class SingleFlight:
    """Concurrent callers with the same key share one running task (RESEARCH_SPEC.md section 8.1 step 3).
    The key is released when the task ends, so a failed build can be retried by the next request."""

    def __init__(self):
        self._tasks: dict[str, asyncio.Task] = {}

    async def run(self, key: str, factory: Callable[[], Awaitable[T]]) -> T:
        task = self._tasks.get(key)
        if task is None:
            task = asyncio.ensure_future(factory())
            self._tasks[key] = task
            task.add_done_callback(lambda done, key=key: self._release(key, done))
        # shield: one caller timing out or disconnecting must not cancel the build for everyone else
        return await asyncio.shield(task)

    def _release(self, key: str, task: asyncio.Task) -> None:
        if self._tasks.get(key) is task:
            del self._tasks[key]
        if not task.cancelled():
            task.exception()  # mark retrieved, so a failure nobody awaited is not logged as "never retrieved"

    def running(self, key: str) -> bool:
        return key in self._tasks


class CachingFetcher:
    """fetch_page backend: the 24-hour page cache in front of SafeFetcher, with each URL fetched once at a time."""

    def __init__(self, store: ResearchStore, fetcher: SafeFetcher | None = None, max_age_seconds: float = PAGE_CACHE_SECONDS):
        self._store = store
        self._fetcher = fetcher or SafeFetcher()
        self._max_age = max_age_seconds
        self._flight = SingleFlight()

    async def fetch(self, url: str) -> tuple[int, FetchedPage]:
        """(page_id, page). FetchError from SafeFetcher passes through; failures are never cached."""
        url = url.strip()
        cached = await asyncio.to_thread(self._store.cached_page, url, self._max_age)
        if cached:
            return cached
        return await self._flight.run(url, lambda: self._fetch_and_save(url))

    async def _fetch_and_save(self, url: str) -> tuple[int, FetchedPage]:
        page = await self._fetcher.fetch(url)
        page_id = await asyncio.to_thread(self._store.save_page, page)
        return page_id, page
