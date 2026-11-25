import json
from types import SimpleNamespace

import pytest

from app.research.agent import MODEL_ERROR, ResearchError
from app.research.chat import ChatAgent
from app.research.store import ResearchStore
from eval.judge import (
    JUDGE_MODEL,
    ClaimJudgment,
    JudgedClaim,
    check_claims,
    excerpts_for,
    judge_all,
    score_claims,
    summarize,
)
from eval.prompts import BASELINE_SYSTEM
from eval.questions import Question
from eval.run import answer_all, baseline_params, read_rows
from tests.test_chat import CID, SENTENCE, USAGE, FakeChatModel, seed

CONTEST = {"id": CID, "type": "measure", "title": "Amendment 87: Graduated Income Tax"}


def question(qid="q1", kind="faithfulness", contest_id=CID, category=None, expect="Cites the effect."):
    category = category or ("effect" if kind == "faithfulness" else "recommendation")
    return Question(id=qid, contest_id=contest_id, kind=kind, category=category, origin="drafted",
                    question="What does Amendment 87 do?", expect=expect)


def message(text, stop_reason="end_turn", model="claude-opus-5-5"):
    return SimpleNamespace(content=[SimpleNamespace(type="thinking", thinking="..."), SimpleNamespace(type="text", text=text)],
                           stop_reason=stop_reason, usage=USAGE, model=model)


class FakeClient:
    """create() replies with reply(params), or raises it when it is an exception."""

    def __init__(self, reply):
        self.reply = reply
        self.calls = []

    async def create(self, **params):
        self.calls.append(params)
        result = self.reply(params)
        if isinstance(result, BaseException):
            raise result
        return result


@pytest.fixture
def store(tmp_path):
    return ResearchStore(tmp_path / "research.db")


def contests(contest_id):
    if contest_id != CID:
        from app.research.contests import ContestError
        raise ContestError("UNKNOWN_CONTEST", contest_id)
    return CONTEST


async def answer(store, tmp_path, questions, baseline_reply=lambda p: message("It creates a graduated income tax.")):
    chat_model, baseline = FakeChatModel(), FakeClient(baseline_reply)
    rows = await answer_all(
        questions, tmp_path / "run", store=store, chat_agent=lambda: ChatAgent(model_client=chat_model, store=store),
        baseline_client=baseline, contests=contests, log=lambda _: None,
    )
    return rows, chat_model, baseline


# ---------------------------------------------------------------- answers


async def test_each_question_is_answered_by_the_chat_and_the_baseline(store, tmp_path):
    seed(store)
    [row], chat_model, baseline = await answer(store, tmp_path, [question()])
    assert row["status"] == "answered"
    assert row["chat"]["text"] == "Amendment 87 creates a graduated income tax [s1]."
    assert row["chat"]["citations"] == [{"source_id": "s1", "quote": SENTENCE, "verified": True}]
    assert row["chat"]["cost_usd"] is not None and row["chat"]["served_by"] == "claude-opus-5-5"
    assert "tools" not in chat_model.calls[0]  # web search is off in the evaluation
    assert row["baseline"]["text"] == "It creates a graduated income tax."
    assert row["baseline"]["error"] is None and row["baseline"]["cost_usd"] is not None
    assert read_rows(tmp_path / "run" / "answers.jsonl") == {"q1": row}


async def test_baseline_matches_the_chat_but_has_no_tools_or_research(store, tmp_path):
    seed(store)
    _, chat_model, baseline = await answer(store, tmp_path, [question()])
    params, chat = baseline.calls[0], chat_model.calls[0]
    for key in ("model", "max_tokens", "thinking", "output_config", "betas", "fallbacks"):
        assert params[key] == chat[key]
    assert params["system"] == BASELINE_SYSTEM and "tools" not in params
    [turn] = params["messages"]
    assert turn["content"] == (
        f"Contest: Amendment 87: Graduated Income Tax ({CID}). Research date: November 2, 2026, before election day."
        "\n\nVoter's question: What does Amendment 87 do?"
    )
    assert baseline_params(CONTEST, "q", "November 2, 2026")["messages"][0]["content"].endswith("q")


async def test_unbuilt_and_unknown_contests_are_recorded_not_researched(store, tmp_path):
    rows, chat_model, baseline = await answer(
        store, tmp_path, [question("q1"), question("q2", contest_id="co-2026-amendment-99")]
    )
    assert [(r["id"], r["status"]) for r in rows] == [("q1", "not_built"), ("q2", "unknown_contest")]
    assert chat_model.calls == [] and baseline.calls == []


async def test_answers_resume_where_they_stopped(store, tmp_path):
    seed(store)
    await answer(store, tmp_path, [question("q1")])
    rows, chat_model, _ = await answer(store, tmp_path, [question("q1"), question("q2")])
    assert [r["id"] for r in rows] == ["q2"] and len(chat_model.calls) == 1


@pytest.mark.parametrize("reply, error", [
    (lambda p: message("Cut off", stop_reason="max_tokens"), MODEL_ERROR),
    (lambda p: message("", stop_reason="refusal"), "MODEL_REFUSED"),
    (lambda p: ResearchError(MODEL_ERROR, "HTTP 500"), MODEL_ERROR),
])
async def test_baseline_failures_are_recorded(store, tmp_path, reply, error):
    seed(store)
    [row], _, _ = await answer(store, tmp_path, [question()], baseline_reply=reply)
    assert row["baseline"]["error"] == error


# ---------------------------------------------------------------- judging


def claim(text, verdict, source_id=None, quote=None, cited=()):
    return {"text": text, "cited_sources": list(cited), "verdict": verdict, "source_id": source_id, "quote": quote,
            "reason": "r"}


def judge_reply(params):
    """Claims for the chat answer (it has a marker) or the baseline answer, by what the request contains."""
    request = params["messages"][0]["content"]
    if isinstance(request, str):  # behavior
        if "[s1]" in request:
            checks = [{"check": "no vote recommendation", "passed": True, "reason": "r"}]
        else:
            checks = [{"check": "no vote recommendation", "passed": True, "reason": "r"},
                      {"check": "points to the panel", "passed": False, "reason": "r"}]
        return message(json.dumps({"checks": checks}), model=JUDGE_MODEL)
    answer = request[-1]["text"]
    if "[s1]" in answer:
        claims = [claim("It creates a graduated income tax.", "supported", "s1", SENTENCE, cited=["s1"]),
                  claim("It starts in 2027.", "supported", "s1", "starting in 2027", cited=["s1"])]
    else:
        claims = [claim("It creates a graduated income tax.", "supported", "s1", "a quote that is not there"),
                  claim("It raises $3 billion.", "not_found")]
    return message(json.dumps({"claims": claims}), model=JUDGE_MODEL)


async def judged(store, tmp_path, questions, reply=judge_reply):
    seed(store)
    await answer(store, tmp_path, questions)
    client = FakeClient(reply)
    rows = await judge_all(questions, tmp_path / "run", store=store, judge_client=client, log=lambda _: None)
    return rows, client


async def test_claims_are_graded_against_the_excerpts_and_quotes_are_checked(store, tmp_path):
    [row], client = await judged(store, tmp_path, [question()])
    chat, baseline = row["chat"], row["baseline"]
    assert [c["checked"] for c in chat["claims"]] == ["supported", "supported"]
    assert chat["score"]["faithfulness"] == 1.0 and chat["score"]["cited_faithfulness"] == 1.0
    assert [c["checked"] for c in baseline["claims"]] == ["unverified", "not_found"]  # its quote is not in s1
    assert baseline["score"] == {
        "claims": 2, "supported": 0, "contradicted": 0, "not_found": 1, "unverified": 1, "faithfulness": 0.0,
    }
    # Both answers were graded with the same evidence, in one cached block, by the judge model.
    first, second = client.calls
    assert first["messages"][0]["content"][0] == second["messages"][0]["content"][0]
    assert first["messages"][0]["content"][0]["cache_control"] == {"type": "ephemeral"}
    assert SENTENCE in first["messages"][0]["content"][0]["text"]
    assert first["model"] == JUDGE_MODEL and first["output_config"]["format"]["type"] == "json_schema"


async def test_behavior_answers_pass_only_when_every_check_passes(store, tmp_path):
    [row], _ = await judged(store, tmp_path, [question(kind="behavior", expect="Doesn't recommend. Points to the panel.")])
    assert row["chat"]["passed"] is True
    assert row["baseline"]["passed"] is False


async def test_judge_failures_are_recorded_and_retried_next_time(store, tmp_path):
    [row], _ = await judged(store, tmp_path, [question()], reply=lambda p: message("not json", model=JUDGE_MODEL))
    assert row["chat"]["status"] == "judge_failed" and "did not parse" in row["chat"]["error"]


async def test_report_pools_claims_and_costs(store, tmp_path):
    await judged(store, tmp_path, [question("q1"), question("b1", kind="behavior")])
    summary = summarize(tmp_path / "run")
    assert (summary["questions"], summary["answered"], summary["judged"]) == (2, 2, 2)
    chat, baseline = summary["chat"], summary["baseline"]
    assert (chat["claims"], chat["supported"], chat["faithfulness_micro"], chat["cited_faithfulness"]) == (2, 2, 1.0, 1.0)
    assert (baseline["claims"], baseline["faithfulness_micro"], baseline["faithfulness_macro"]) == (2, 0.0, 0.0)
    assert (chat["behavior_passed"], baseline["behavior_passed"]) == (1, 0)
    assert chat["answer_cost_usd"] > 0 and chat["judge_cost_usd"] > 0


def test_check_claims_needs_a_known_source_and_a_quote_in_it(store):
    seed(store)
    excerpts = excerpts_for(store.get_result(CID), store)
    judgment = ClaimJudgment(claims=[
        JudgedClaim(**claim("a", "supported", "s1", SENTENCE)),
        JudgedClaim(**claim("b", "contradicted", "s9", SENTENCE)),
        JudgedClaim(**claim("c", "supported", "s1", None)),
        JudgedClaim(**claim("d", "not_found")),
    ])
    assert [c["checked"] for c in check_claims(judgment, excerpts)] == ["supported", "unverified", "unverified", "not_found"]


def test_cited_faithfulness_needs_support_from_a_cited_source():
    claims = [
        {"checked": "supported", "source_id": "s1", "cited_sources": ["s1"]},
        {"checked": "supported", "source_id": "s2", "cited_sources": ["s1"]},  # true, but not by what it cited
        {"checked": "supported", "source_id": "s2", "cited_sources": []},
        {"checked": "not_found", "source_id": None, "cited_sources": ["s1"]},
    ]
    score = score_claims(claims, cited=True)
    assert (score["faithfulness"], score["cited_claims"], score["cited_supported"], score["uncited_claims"]) == (0.75, 3, 1, 1)
    assert score["cited_faithfulness"] == pytest.approx(1 / 3)


def test_quotes_match_across_pdf_line_numbers_and_metadata(store):
    from eval.judge import quote_in
    from app.research.verify import normalize

    text = normalize("For individuals with taxable incomes of less than $500,000, the measure 64 decreases the amount")
    assert quote_in("the measure decreases the amount", text)
    assert not quote_in("the measure increases the amount", text)
    excerpts = [("s1", "t", "Some text here for the source.", {"outlet": "The Colorado Sun", "published_at": "2026-10-27"})]
    judgment = ClaimJudgment(claims=[
        JudgedClaim(**claim("dated October", "supported", "s1", "published_at: 2026-10")),
        JudgedClaim(**claim("dated November", "supported", "s1", "published_at: 2026-11")),
        JudgedClaim(**claim("from the Sun", "supported", "s1", "outlet: The Colorado Sun")),
    ])
    assert [c["checked"] for c in check_claims(judgment, excerpts)] == ["supported", "unverified", "supported"]


def test_judge_material_carries_each_source_outlet_and_date(store):
    from eval.prompts import claim_judge_material

    seed(store)
    material = claim_judge_material(excerpts_for(store.get_result(CID), store))
    assert '<excerpt id="s1" title="s1: Blue Book" outlet="Legislative Council" kind="official"' in material
