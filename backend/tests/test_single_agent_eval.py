"""The single-agent comparison (eval/single_agent.py): its loop with a scripted model, and the scoring."""

import copy
import json
from types import SimpleNamespace

import pytest

from app.comparison import data
from app.research.fetch import FetchedPage
from app.research.store import CachingFetcher, ResearchStore
from eval import single_agent as sa

A87 = "co-2026-amendment-87"
CONTEST = {"id": A87, "type": "measure", "title": "Amendment 87", "official_urls": []}
URL = "https://example.org/amendment-87"
TEXT = ("Amendment 87 would replace the flat income tax with graduated rates that rise to 8.4 percent on income "
        "above $500,000. The new revenue would go to K-12 education and health care.")
QUOTE = "replace the flat income tax with graduated rates"


class FakeFetcher:
    async def fetch(self, url):
        return FetchedPage(url=url, final_url=url, domain="example.org", content_type="text/html", title="Explainer",
                           outlet="example.org", published_at="2026-10-01", text=TEXT,
                           retrieved_at="2026-11-13T00:00:00+00:00")


class FakeSearch:
    name = "fake"

    async def search(self, query, recency="any", before=None):
        return []


def usage():
    return SimpleNamespace(input_tokens=1000, output_tokens=200, cache_read_input_tokens=0, cache_creation_input_tokens=0)


def reply(*blocks):
    stop = "tool_use" if any(b.type == "tool_use" for b in blocks) else "end_turn"
    return SimpleNamespace(content=list(blocks), stop_reason=stop, usage=usage(), model="claude-opus-5-5")


def call(name, tool_id, **tool_input):
    return SimpleNamespace(type="tool_use", id=tool_id, name=name, input=tool_input)


class FakeModel:
    def __init__(self, steps):
        self.steps = list(steps)
        self.requests = []

    async def create(self, **params):
        self.requests.append(copy.deepcopy(params["messages"]))
        return self.steps.pop(0)


def issue(topic, alignment, statements, citations=None):
    return {"topic_id": topic, "statements": [{"statement_id": s, "position": p} for s, p in statements],
            "alignment": alignment, "contest_detail": "Adds graduated rates", "explanation": "Your answer was clear.",
            "citations": citations if citations is not None else [{"source_id": "s1", "quote": QUOTE}]}


def subject(key=A87, issues=(), not_answered=(), not_in_research=(), narrative="Some match. The final decision is yours."):
    return {"subject_key": key, "issues": list(issues), "not_answered": list(not_answered),
            "not_in_research": list(not_in_research), "alignment_points": [], "difference_points": [],
            "narrative": narrative}


P1_A87 = [
    issue("taxes_spending", "differs", [("s01", "supports"), ("s02", "opposes"), ("s03", "opposes")]),
    issue("healthcare", "matches", [("s06", "supports"), ("s07", "not_addressed")]),
    issue("education", "matches", [("s08", "supports"), ("s09", "not_addressed")]),
    issue("business_labor", "unclear", [("s04", "not_addressed"), ("s05", "not_addressed")]),
]


def view(name="P1"):
    return data.profile_view(sa.load_profile(sa.Case(name, "A87")))


@pytest.fixture
def store(tmp_path):
    return ResearchStore(tmp_path / "research.db")


def agent(store, steps):
    model = FakeModel(steps)
    return sa.SingleAgent(model_client=model, store=store, search=FakeSearch(), fetcher=CachingFetcher(store, FakeFetcher())), model


# ---------------------------------------------------------------- the loop


async def test_single_agent_researches_then_submits(store):
    submission = {"subjects": [subject(issues=P1_A87, not_in_research=["abortion"])]}
    single, model = agent(store, [
        reply(call("get_contest", "t1", contest_id=A87)),
        reply(call("fetch_page", "t2", url=URL, start=None, find=None)),
        reply(call(sa.SUBMIT, "t3", **submission)),
    ])
    row = await single.compare(CONTEST, view())
    assert row["error"] is None and row["submission"] == submission
    assert row["tool_calls"] == 2 and row["requests"] == 3 and row["cost_usd"] > 0
    first = model.requests[0][0]["content"]
    assert first.startswith(f"Contest: {A87}. Research date: November 2, 2026")
    assert '"stance"' in first and "Abortion" in first
    fetched = json.loads(model.requests[2][-1]["content"][0]["content"])
    assert fetched["source_id"] == "s1"
    assert store.get_run(row["run_id"]).status == "succeeded"


async def test_wrong_subject_gets_feedback_then_is_accepted(store):
    wrong = {"subjects": [subject(key="co-2026-amendment-84")]}
    right = {"subjects": [subject()]}
    single, model = agent(store, [reply(call(sa.SUBMIT, "t1", **wrong)), reply(call(sa.SUBMIT, "t2", **right))])
    row = await single.compare(CONTEST, view())
    assert row["submission"] == right
    feedback = model.requests[1][-1]["content"][0]
    assert feedback["is_error"] and "not accepted" in feedback["content"]


async def test_no_submission_fails_after_nudges(store):
    talk = SimpleNamespace(type="text", text="Thinking.")
    single, _ = agent(store, [reply(talk), reply(talk), reply(talk)])
    row = await single.compare(CONTEST, view())
    assert row["submission"] is None and "did not submit" in row["error"]
    assert store.get_run(row["run_id"]).status == "failed"


def test_submission_errors_name_unknown_topics():
    errors = sa.submission_errors({"subjects": [subject(not_answered=["taxes"])]}, CONTEST)
    assert errors and "unknown topic IDs ['taxes']" in errors[0]


def test_tools_are_the_research_tools_plus_submit():
    assert [t["name"] for t in sa.TOOLS] == ["fetch_page", "get_contest", "get_source_lean", "search_web", sa.SUBMIT]


# ---------------------------------------------------------------- scoring


@pytest.mark.parametrize(
    "positions, expected",
    [
        ({"s01": "supports"}, "matches"),  # P1 s01 = +2
        ({"s03": "supports"}, "differs"),  # P1 s03 = -2
        ({"s01": "supports", "s03": "supports"}, "mixed"),
        ({"s01": "both"}, "mixed"),
        ({"s01": "not_addressed"}, "unclear"),
        ({"s12": "supports"}, "unclear"),  # Neutral answer
    ],
)
def test_rule_label(positions, expected):
    stances = {sid: st for topic in view().answers.values() for sid, st in topic.items()}
    assert sa.rule_label(positions, stances) == expected


def test_score_labels_against_the_hand_labels():
    expected = sa.labeled_cases()[("profile_fiscal_con_social_lib.json", A87)]
    answer = sa.normalize_single({"subjects": [subject(issues=P1_A87[:3], not_in_research=["abortion"])]})
    scored = sa.score_labels(answer, expected)
    assert [r["got"] for r in scored["labels"]] == ["differs", "matches", "matches", "missing"]
    assert [r["ok"] for r in scored["labels"]] == [True, True, True, False]
    assert scored["labels"][3]["ok_if_missing_is_unclear"]  # business_labor accepts unclear
    assert scored["not_in_research_ok"] and scored["not_answered_ok"]


def test_rule_checks_find_a_label_that_contradicts_its_own_positions():
    bad = issue("healthcare", "differs", [("s06", "supports"), ("s07", "not_addressed")])
    answer = sa.normalize_single({"subjects": [subject(issues=[bad])]})
    rules = sa.rule_checks(answer, view(), CONTEST)
    assert rules["label_matches_own_positions"] == [False]
    assert any("own positions give matches" in p for p in rules["problems"])


def test_rule_checks_find_not_sure_topics_banned_phrases_and_a_missing_closing():
    compared = issue("guns", "matches", [("s14", "supports")])  # P1 marked guns Not sure
    answer = sa.normalize_single({"subjects": [subject(issues=[compared], narrative="You should vote yes on this.")]})
    problems = sa.rule_checks(answer, view(), CONTEST)["problems"]
    assert any("marked Not sure" in p for p in problems)
    assert any("you should vote" in p for p in problems)
    assert any("closing sentence" in p for p in problems)


def test_rule_checks_find_issues_out_of_tier_order_and_unjudged_statements():
    healthcare = issue("healthcare", "matches", [("s06", "supports")])  # s07 answered but not judged
    taxes = P1_A87[0]
    answer = sa.normalize_single({"subjects": [subject(issues=[healthcare, taxes])]})  # tier 2 before tier 1
    problems = sa.rule_checks(answer, view(), CONTEST)["problems"]
    assert any("tier order" in p for p in problems)
    assert any("unjudged (s07)" in p for p in problems)


def test_edge_checks_for_the_edge_case_profile():
    case = sa.Case("P3", "P134")
    good = sa.normalize_single({"subjects": [subject(
        key="co-2026-proposition-134",
        issues=[issue("gender_lgbtq", "unclear", [("s16", "supports"), ("s17", "opposes")]),
                issue("education", "unclear", [("s08", "not_addressed")])],
        not_answered=["taxes_spending"], not_in_research=["abortion", "elections", "business_labor"])]})
    assert all(sa.edge_checks(good, case).values())
    bad = sa.normalize_single({"subjects": [subject(
        key="co-2026-proposition-134",
        issues=[issue("gender_lgbtq", "matches", [("s16", "supports")]),
                issue("taxes_spending", "unclear", [("s01", "not_addressed")]),
                issue("education", "unclear", [("s08", "supports"), ("s09", "supports")])])]})
    failed = [name for name, ok in sa.edge_checks(bad, case).items() if not ok]
    assert set(failed) == {"Not sure taxes never compared", "education judged on s08 only", "abortion listed as not in research",
                           "taxes listed as not answered", "gender topic (Neutral only) is unclear"}


async def test_quote_checks_read_the_run_pages(store):
    submission = {"subjects": [subject(issues=[
        issue("taxes_spending", "differs", [("s01", "supports")],
              [{"source_id": "s1", "quote": QUOTE}, {"source_id": "s1", "quote": "a quote that is not on the page at all"},
               {"source_id": "s9", "quote": QUOTE}]),
        issue("healthcare", "matches", [("s06", "supports")], []),
    ])]}
    single, _ = agent(store, [reply(call("fetch_page", "t1", url=URL, start=None, find=None)), reply(call(sa.SUBMIT, "t2", **submission))])
    row = await single.compare(CONTEST, view())
    checks = sa.quote_checks(row, store)
    assert checks == {"quotes": 3, "found": 1, "not_found": 1, "unknown_source": 1, "issues_without_citation": 1,
                      "pages_fetched": 1, "pages_after_cutoff": []}


def test_normalize_pipeline_keys_candidates_by_id():
    result = {"contest_id": "co-2026-us-senate", "subjects": [
        {"candidate_id": "co-2026-us-senate--a", "issues": [{"topic_id": "guns", "alignment": "unclear",
                                                             "statements": [{"statement_id": "s14", "stance": 1}],
                                                             "contest_detail": "x", "explanation": "y"}],
         "not_answered": [], "not_in_research": [], "alignment_points": [], "difference_points": [],
         "narrative": "N. The final decision is yours."}]}
    answer = sa.normalize_pipeline(result)
    assert list(answer.subjects) == ["co-2026-us-senate--a"]
    assert answer.subjects["co-2026-us-senate--a"]["issues"]["guns"]["statements"] == {"s14": None}


def test_cases_cover_three_profiles_and_four_contests():
    assert len(sa.CASES) == 12 and sa.CASES[0].id == "P1-A87"
    assert sum(1 for c in sa.CASES if (c.profile_file, c.contest_id) in sa.labeled_cases()) == 6


def test_a_retried_answer_replaces_the_failed_one():
    rows = [{"case": "P1-A87", "attempt": 1, "error": "HTTP 400"}, {"case": "P1-A84", "attempt": 1, "error": None},
            {"case": "P1-A87", "attempt": 1, "error": None}]
    assert sa.latest_rows(rows) == [rows[2], rows[1]]


def test_score_says_when_the_output_folder_does_not_exist(tmp_path):
    with pytest.raises(SystemExit, match="does not exist"):
        sa.score(tmp_path / "missing")


def test_measures_and_the_senate_race_are_reported_apart():
    assert {sa.kind_of(case) for case in sa.CASES if case.contest == "SEN"} == {"senate"}
    assert {sa.kind_of(case) for case in sa.CASES if case.contest != "SEN"} == {"measure"}
