"""Run the chat evaluation (RESEARCH_SPEC.md section 16).

Each question is answered twice, by the chat (stored research, API citations, web search off) and by the
no-retrieval baseline (same model, same question and research date, no tools, no stored research). Then
judge.py grades both. Every step writes JSON Lines under --out and skips questions already done, so a run
can be resumed.

    uv run --env-file .env python -m eval.run answer --out eval/runs/2026-11-25
    uv run --env-file .env python -m eval.run judge  --out eval/runs/2026-11-25
    uv run python -m eval.run report --out eval/runs/2026-11-25

`answer` and `judge` call the API and cost money. They read the prebuilt results from KYV_RESEARCH_DB and the
contest records from KYV_CONTESTS_PATH. `--only S1,q06` limits a step to some questions.
"""

import argparse
import asyncio
import json
from collections.abc import Callable
from pathlib import Path

from app.research.agent import BETAS, MODEL_ERROR, AnthropicModel, ResearchError, Usage
from app.research.chat import EFFORT, MAX_TOKENS, MODEL, AnthropicChatModel, ChatAgent, ChatRequest
from app.research.contests import ContestError, get_contest
from app.research.cutoff import parse_day, research_date, sources_before
from app.research.service import _current
from app.research.store import ResearchStore
from eval.prompts import BASELINE_SYSTEM, BASELINE_VERSION, baseline_request
from eval.questions import Question, load_questions

ANSWERS = "answers.jsonl"


# ---------------------------------------------------------------- one answer each


async def answer_with_chat(agent: ChatAgent, store: ResearchStore, contest: dict, stored, question: Question) -> dict:
    """The chat's answer as the app streams it: text with [sN] markers, the cited passages, and the run's cost."""
    text, sources, error = [], None, None
    request = ChatRequest(contest_id=contest["id"], question=question.question)
    async for name, data in agent.answer(contest, stored, request):
        if name == "delta":
            text.append(data["text"])
        elif name == "sources":
            sources = data
        elif name == "error":
            error = data["code"]
    run = store.latest_run("chat", contest["id"])
    usage = run.usage if run else {}
    return {
        "text": "".join(text),
        "error": error,
        "citations": (sources or {}).get("citations", []),
        "unverified_markers": (sources or {}).get("unverified_markers", []),
        "cost_usd": run.cost_usd if run else None,
        "served_by": usage.get("served_by"),
        "usage": usage,
    }


def baseline_params(contest: dict, question: str, day: str, model: str = MODEL, effort: str = EFFORT) -> dict:
    """The chat's model, effort, thinking and output limit, with no tools and no research material."""
    return {
        "model": model,
        "max_tokens": MAX_TOKENS,
        "system": BASELINE_SYSTEM,
        "messages": [{"role": "user", "content": baseline_request(contest, question, day)}],
        "thinking": {"type": "adaptive"},
        "output_config": {"effort": effort},
        "betas": BETAS,
        "fallbacks": "default",
    }


async def answer_with_baseline(model_client, contest: dict, question: Question, day: str) -> dict:
    params = baseline_params(contest, question.question, day)
    try:
        final = await model_client.create(**params)
    except ResearchError as exc:
        return {"text": "", "error": exc.code, "detail": exc.detail, "cost_usd": None, "served_by": None, "usage": {}}
    usage = Usage()
    usage.add(final.usage)
    served_by = getattr(final, "model", None) or params["model"]
    text = "".join(block.text for block in final.content if getattr(block, "type", None) == "text")
    error = {"refusal": "MODEL_REFUSED", "max_tokens": MODEL_ERROR}.get(final.stop_reason)
    return {
        "text": text,
        "error": error,
        "cost_usd": usage.cost(served_by),
        "served_by": served_by,
        "usage": usage.__dict__.copy(),
        "prompt_version": BASELINE_VERSION,
    }


def day_of(stored) -> str:
    """The research date the chat answered as of, so the baseline gets the same one."""
    cutoff = parse_day(stored.result.get("sources_before")) or sources_before()
    day = research_date(cutoff) if cutoff else None
    return f"{day:%B} {day.day}, {day.year}" if day else "today"


# ---------------------------------------------------------------- the set


def read_rows(path: Path) -> dict[str, dict]:
    if not path.exists():
        return {}
    rows = {}
    for line in path.read_text().splitlines():
        if line.strip():
            row = json.loads(line)
            rows[row["id"]] = row
    return rows


def append_row(path: Path, row: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a") as out:
        out.write(json.dumps(row, ensure_ascii=False) + "\n")


async def answer_all(
    questions: list[Question],
    out: Path,
    *,
    store: ResearchStore,
    chat_agent: Callable[[], ChatAgent],
    baseline_client,
    contests: Callable[[str], dict] = get_contest,
    log: Callable[[str], None] = print,
) -> list[dict]:
    """Answer each question not yet in answers.jsonl. A contest with no current stored result is recorded as
    not_built (the chat would start a build, which the evaluation never does)."""
    path = out / ANSWERS
    done = read_rows(path)
    rows = []
    for question in questions:
        if question.id in done:
            continue
        row = {"id": question.id, "contest_id": question.contest_id, "kind": question.kind, "question": question.question}
        try:
            contest = contests(question.contest_id)
        except ContestError as exc:
            row["status"] = exc.code.lower()
        else:
            stored = await asyncio.to_thread(store.get_result, question.contest_id)
            if not _current(stored):
                row["status"] = "not_built"
            else:
                # One after the other: the chat run's cost is read back from the store by contest.
                chat = await answer_with_chat(chat_agent(), store, contest, stored, question)
                baseline = await answer_with_baseline(baseline_client, contest, question, day_of(stored))
                row.update(status="answered", research_run=stored.run_id, chat=chat, baseline=baseline)
        append_row(path, row)
        rows.append(row)
        log(f"{question.id:4} {row['status']}")
    return rows


# ---------------------------------------------------------------- CLI


def _selected(only: str | None) -> list[Question]:
    questions = load_questions().questions
    if not only:
        return questions
    wanted = {part.strip() for part in only.split(",") if part.strip()}
    unknown = wanted - {q.id for q in questions}
    if unknown:
        raise SystemExit(f"unknown question IDs: {', '.join(sorted(unknown))}")
    return [q for q in questions if q.id in wanted]


def main(argv: list[str] | None = None) -> None:
    from eval.judge import judge_all, print_report, summarize

    parser = argparse.ArgumentParser(prog="python -m eval.run")
    parser.add_argument("step", choices=["answer", "judge", "report"])
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--only", help="comma-separated question IDs")
    args = parser.parse_args(argv)
    questions = _selected(args.only)
    store = ResearchStore()

    if args.step == "answer":
        chat_model = AnthropicChatModel()  # one client for every question; search=None turns web search off
        asyncio.run(answer_all(
            questions, args.out, store=store, chat_agent=lambda: ChatAgent(model_client=chat_model, store=store),
            baseline_client=AnthropicModel(),
        ))
    elif args.step == "judge":
        asyncio.run(judge_all(questions, args.out, store=store, judge_client=AnthropicModel()))
    summary = summarize(args.out)
    (args.out / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")
    print_report(summary)


if __name__ == "__main__":
    main()
