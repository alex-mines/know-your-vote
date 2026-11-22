"""Run the same research queries through Tavily and Brave and summarize the results.

Usage: cd backend && uv run python scripts/search_trial.py --out <dir>
Reads TAVILY_API_KEY and BRAVE_API_KEY from the environment or backend/.env.
Writes raw results (with third-party snippets) and a summary to <dir>. Keep raw results out of the repo.
"""

import argparse
import asyncio
import json
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.research.search import BraveSearch, SearchError, TavilySearch  # noqa: E402

QUERIES = [
    ("measure", "Colorado Amendment 81 2026 supporters and opponents"),
    ("measure", "Colorado Amendment 81 Brighter Colorado Colorado Communities First donors"),
    ("measure", "Colorado Amendment 87 graduated income tax 2026"),
    ("measure", "Colorado Amendment 87 fiscal impact Legislative Council"),
    ("measure", "Colorado Proposition 136 income tax cap 4.4% opposition"),
    ("measure", "Colorado Proposition NN TABOR K-12 education 2026"),
    ("measure", "Colorado Amendment 84 voter identification number mail ballot"),
    ("measure", "Colorado Proposition 134 school sports sex requirement issue committee"),
    ("official", "Colorado 2026 ballot information booklet blue book"),
    ("candidate", "John Hickenlooper 2026 Senate campaign issues"),
    ("candidate", "Mark Baisley 2026 Senate positions"),
    ("candidate", "Colorado 2026 governor race candidates positions"),
]

OFFICIAL_SUFFIXES = (".gov", ".state.co.us")
REFERENCE = {"ballotpedia.org", "en.wikipedia.org", "wikipedia.org", "votesmart.org", "justfacts.votesmart.org", "vote411.org"}
NEWS = {
    "coloradosun.com", "denverpost.com", "cpr.org", "coloradopolitics.com", "9news.com", "denver7.com",
    "axios.com", "kdvr.com", "coloradonewsline.com", "denvergazette.com", "thedenverchannel.com",
    "cbsnews.com", "kunc.org", "gazette.com", "westword.com", "aspentimes.com", "summitdaily.com",
    "durangoherald.com", "apnews.com", "nytimes.com", "reuters.com", "politico.com", "thehill.com",
    "coloradoan.com", "chieftain.com", "kktv.com", "krdo.com", "fox31.com", "kiowacountypress.net",
    "coloradotimesrecorder.com", "complete-colorado.com", "washingtonexaminer.com", "foxnews.com",
    "nbcnews.com", "cnn.com", "npr.org", "rmpbs.org", "denverite.com", "chalkbeat.org", "steamboatpilot.com",
    "vaildaily.com", "postindependent.com", "greeleytribune.com", "dailycamera.com", "timescall.com",
}


def classify(domain: str) -> str:
    if domain.endswith(OFFICIAL_SUFFIXES) or domain in {"colorado.gov", "coloradosos.gov", "leg.colorado.gov"}:
        return "official"
    if domain in REFERENCE or domain.endswith(".wikipedia.org"):
        return "reference"
    if domain in NEWS:
        return "news"
    return "other"


def load_env_file(path: Path) -> None:
    if not path.exists():
        return
    for line in path.read_text().splitlines():
        if "=" in line and not line.lstrip().startswith("#"):
            key, value = line.split("=", 1)
            os.environ.setdefault(key.strip(), value.strip())


async def run_provider(provider, pause: float) -> list[dict]:
    rows = []
    for kind, query in QUERIES:
        start = time.perf_counter()
        try:
            results = await provider.search(query)
            error = None
        except SearchError as exc:
            results, error = [], exc.code
        elapsed = time.perf_counter() - start
        rows.append({
            "kind": kind,
            "query": query,
            "seconds": round(elapsed, 2),
            "error": error,
            "results": [r.as_dict() | {"class": classify(r.domain)} for r in results],
        })
        await asyncio.sleep(pause)
    return rows


def summarize(rows: list[dict]) -> dict:
    counts = {"official": 0, "reference": 0, "news": 0, "other": 0}
    domains = set()
    for row in rows:
        for result in row["results"]:
            counts[result["class"]] += 1
            domains.add(result["domain"])
    ok = [r for r in rows if not r["error"]]
    return {
        "queries": len(rows),
        "errors": len(rows) - len(ok),
        "results": sum(len(r["results"]) for r in rows),
        "median_seconds": sorted(r["seconds"] for r in ok)[len(ok) // 2] if ok else None,
        "class_counts": counts,
        "distinct_domains": len(domains),
        "queries_with_official_in_top3": sum(any(x["class"] == "official" for x in r["results"][:3]) for r in rows),
        "queries_with_dated_results": sum(any(x["published_at"] for x in r["results"]) for r in rows),
    }


async def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args()
    load_env_file(Path(__file__).resolve().parents[1] / ".env")
    args.out.mkdir(parents=True, exist_ok=True)

    tavily, brave = await asyncio.gather(
        run_provider(TavilySearch(), pause=0.2),
        run_provider(BraveSearch(), pause=1.1),  # Brave free plan allows 1 request per second
    )
    raw = {"tavily": tavily, "brave": brave}
    summary = {name: summarize(rows) for name, rows in raw.items()}
    (args.out / "search_trial_raw.json").write_text(json.dumps(raw, indent=2))
    (args.out / "search_trial_summary.json").write_text(json.dumps(summary, indent=2))
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    asyncio.run(main())
