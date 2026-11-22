import copy

import pytest

from app.research.fetch import FetchedPage
from app.research.store import ResearchStore
from app.research.verify import (
    MAX_QUOTE_CHARS,
    NO_CITATIONS,
    QUOTE_NOT_FOUND,
    QUOTE_TOO_LONG,
    QUOTE_TOO_SHORT,
    UNBALANCED_NOTE,
    UNKNOWN_SOURCE,
    UNVERIFIED_GAP,
    SourceText,
    compute_balance,
    finish_unverified,
    normalize,
    quote_problem,
    run_sources,
    survey_topic_ids,
    verify_result,
)

TOPICS = ["taxes_spending", "education", "healthcare", "immigration", "crime_drugs"]

BLUE_BOOK = (
    "Amendment 87 proposes amending the Colorado Constitution to: establish a gradu-\n"
    "ated income tax, ranging from 3.7% to 8.4%; remove the uniform tax rate require-\n"
    "ment from the Taxpayer’s Bill of Rights (TABOR); and allocate the revenue to the\n"
    "Colorado Future’s Account, which funds K–12 public school education, health\n"
    "care, and early child care programs. The ﬁscal impact is described in the next section."
)
NEWS_A81 = (
    "Supporters say Amendment 81 helps police coordinate with federal agencies in serious cases. "
    "Opponents say it would make immigrant communities less likely to report crimes to police."
)


def src(text):
    return SourceText.of(text)


# ---------------------------------------------------------------- normalization and quote matching


def test_normalize_plain_quotes_dashes_spaces_and_invisible_characters():
    assert normalize("“Taxpayer’s”  Bill — of Rights") == '"Taxpayer\'s" Bill-of Rights'
    assert normalize("ﬁscal impact") == "fiscal impact"
    assert normalize("re­quire​ment") == "requirement"
    assert normalize("  a \n\n b\t") == "a b"


@pytest.mark.parametrize(
    "quote",
    [
        "establish a graduated income tax, ranging from 3.7% to 8.4%",  # PDF line-break hyphen
        "remove the uniform tax rate requirement from the Taxpayer's Bill of Rights",  # straight apostrophe
        "remove the uniform tax rate requirement from the Taxpayer’s Bill of Rights",  # curly apostrophe
        "funds K-12 public school education, health care, and early child care programs",  # en dash, line break
        "funds K – 12 public school education",  # spaced dash
        "The fiscal impact is described in the next section.",  # ligature and no-break space in the source
    ],
)
def test_real_quotes_from_pdf_text_are_found(quote):
    assert quote_problem(quote, src(BLUE_BOOK)) is None


@pytest.mark.parametrize(
    "quote",
    [
        "establish a graduated income tax, ranging from 3.5% to 8.4%",  # changed number
        "establish a flat income tax, ranging from 3.7% to 8.4%",  # changed word
        "Amendment 87 would raise taxes on every Colorado household",  # made up
        "ESTABLISH A GRADUATED INCOME TAX, ranging from 3.7% to 8.4%",  # case differs
    ],
)
def test_altered_or_invented_quotes_are_not_found(quote):
    assert quote_problem(quote, src(BLUE_BOOK)) == QUOTE_NOT_FOUND


def test_quote_length_limits():
    assert quote_problem("graduated income", src(BLUE_BOOK)) == QUOTE_TOO_SHORT
    assert quote_problem("x" * (MAX_QUOTE_CHARS + 1), src(BLUE_BOOK)) == QUOTE_TOO_LONG
    assert quote_problem("   " + "graduated income" + "   ", src(BLUE_BOOK)) == QUOTE_TOO_SHORT


def test_ellipsis_quote_matches_parts_in_order():
    assert quote_problem("Amendment 87 proposes amending the Colorado Constitution ... allocate the revenue", src(BLUE_BOOK)) is None
    assert quote_problem("Amendment 87 proposes amending…remove the uniform tax rate requirement", src(BLUE_BOOK)) is None


def test_ellipsis_parts_out_of_order_fail():
    assert quote_problem("allocate the revenue to the ... Amendment 87 proposes amending", src(BLUE_BOOK)) == QUOTE_NOT_FOUND


def test_ellipsis_with_a_tiny_part_must_match_literally():
    # "and" is too short to count as an anchor, so the quote is checked whole and fails.
    assert quote_problem("Amendment 87 proposes amending ... and", src(BLUE_BOOK)) == QUOTE_NOT_FOUND


def test_dehyphenation_is_only_a_second_try():
    source = src("Programs for low- and middle-income families.")
    assert quote_problem("Programs for low- and middle-income families", source) is None
    assert quote_problem("Programs for low-and middleincome families", source) is None


# ---------------------------------------------------------------- verify_result


def claim(cid, text, *citations):
    return {"id": cid, "text": text, "citations": [{"source_id": s, "quote": q} for s, q in citations]}


GOOD_TAX = ("s1", "establish a graduated income tax, ranging from 3.7% to 8.4%")
GOOD_TABOR = ("s1", "remove the uniform tax rate requirement from the Taxpayer's Bill of Rights")
GOOD_SUPPORT = ("s2", "Supporters say Amendment 81 helps police coordinate with federal agencies")
GOOD_OPPOSE = ("s2", "Opponents say it would make immigrant communities less likely to report crimes")
FAKE = ("s1", "Amendment 87 would raise taxes on every Colorado household")
GHOST = ("s9", "establish a graduated income tax, ranging from 3.7% to 8.4%")


def draft():
    return {
        "contest_id": "co-2026-amendment-87",
        "measure": {
            "number": "Amendment 87",
            "summary": [claim("c1", "Creates a graduated income tax.", GOOD_TAX), claim("c2", "Raises everyone's taxes.", FAKE)],
            "yes_effect": [claim("c3", "Removes TABOR's uniform rate rule.", GOOD_TABOR, FAKE)],
            "arguments_for": [claim("c4", "Better coordination.", GOOD_SUPPORT)],
            "arguments_against": [claim("c5", "Less crime reporting.", GOOD_OPPOSE)],
            "supporters": [
                {"name": "Real Committee", "kind": "issue_committee", "claims": [claim("c6", "Backs it.", GOOD_SUPPORT)]},
                {"name": "Ghost Committee", "kind": "issue_committee", "claims": [claim("c7", "Backs it too.", GHOST)]},
            ],
            "opponents": [],
            "topic_ids": ["taxes_spending", "education", "foreign_policy"],
        },
        "conflicts": [
            {"about": "fiscal impact", "claim_ids": ["c1", "c3"]},
            {"about": "who pays", "claim_ids": ["c1", "c2"]},
        ],
        "outcome": {"result": "failed", "detail": "x", "claims": [claim("c8", "It failed.", FAKE)]},
        "gaps": [],
    }


SOURCES = {"s1": BLUE_BOOK, "s2": NEWS_A81}


def test_verify_keeps_good_claims_and_marks_citations_verified():
    result, report = verify_result(draft(), SOURCES, TOPICS)
    summary = result["measure"]["summary"]
    assert [c["id"] for c in summary] == ["c1"]
    assert summary[0]["citations"] == [{"source_id": "s1", "quote": GOOD_TAX[1], "verified": True}]


def test_verify_drops_bad_citations_but_keeps_claim_with_a_good_one():
    result, _ = verify_result(draft(), SOURCES, TOPICS)
    yes = result["measure"]["yes_effect"][0]
    assert [c["quote"] for c in yes["citations"]] == [GOOD_TABOR[1]]


def test_verify_reports_each_dropped_claim_with_reasons():
    _, report = verify_result(draft(), SOURCES, TOPICS)
    dropped = {d.claim_id: d.reasons for d in report.dropped}
    assert dropped == {
        "c2": [{"source_id": "s1", "reason": QUOTE_NOT_FOUND}],
        "c7": [{"source_id": "s9", "reason": UNKNOWN_SOURCE}],
        "c8": [{"source_id": "s1", "reason": QUOTE_NOT_FOUND}],
    }
    assert report.total_claims == 8 and report.kept_claims == 5
    assert {f["claim_id"] for f in report.failed_citations} == {"c2", "c3", "c7", "c8"}


def test_verify_removes_parties_and_outcomes_left_without_claims():
    result, report = verify_result(draft(), SOURCES, TOPICS)
    assert [p["name"] for p in result["measure"]["supporters"]] == ["Real Committee"]
    assert result["outcome"] is None
    assert result["measure"]["opponents"] == []  # already empty, stays a list
    assert report.removed_containers == 2


def test_verify_prunes_conflicts_that_lost_a_side():
    result, report = verify_result(draft(), SOURCES, TOPICS)
    assert result["conflicts"] == [{"about": "fiscal impact", "claim_ids": ["c1", "c3"]}]
    assert report.pruned_conflicts == 1


def test_verify_removes_unknown_topic_ids():
    result, report = verify_result(draft(), SOURCES, TOPICS)
    assert result["measure"]["topic_ids"] == ["taxes_spending", "education"]
    assert report.removed_topic_ids == ["foreign_policy"]


def test_verify_does_not_change_the_draft():
    original = draft()
    before = copy.deepcopy(original)
    verify_result(original, SOURCES, TOPICS)
    assert original == before


def test_claim_with_no_citations_is_dropped():
    _, report = verify_result({"measure": {"summary": [claim("c1", "Uncited.")]}}, SOURCES, TOPICS)
    assert report.dropped[0].reasons == [{"source_id": None, "reason": NO_CITATIONS}]


def test_duplicate_citations_collapse():
    result, _ = verify_result({"measure": {"summary": [claim("c1", "x", GOOD_TAX, GOOD_TAX)]}}, SOURCES, TOPICS)
    assert len(result["measure"]["summary"][0]["citations"]) == 1


def test_candidate_positions_without_claims_are_removed():
    candidate_draft = {
        "candidate": {
            "office": "US Senate",
            "candidates": [
                {
                    "name": "A",
                    "bio": [],
                    "positions": [
                        {"issue_label": "Taxes", "topic_ids": ["taxes_spending"], "claims": [claim("c1", "x", GOOD_TAX)]},
                        {"issue_label": "Invented", "topic_ids": ["guns"], "claims": [claim("c2", "y", FAKE)]},
                    ],
                }
            ],
        }
    }
    result, _ = verify_result(candidate_draft, SOURCES, TOPICS)
    assert [p["issue_label"] for p in result["candidate"]["candidates"][0]["positions"]] == ["Taxes"]
    assert result["candidate"]["candidates"][0]["bio"] == []


@pytest.mark.parametrize(("dropped", "total", "retry"), [(3, 10, False), (4, 10, True), (0, 0, False), (1, 3, True)])
def test_retry_threshold_is_more_than_30_percent(dropped, total, retry):
    claims = [claim(f"c{i}", "x", FAKE if i < dropped else GOOD_TAX) for i in range(total)]
    _, report = verify_result({"measure": {"summary": claims}}, SOURCES, TOPICS)
    assert report.needs_retry is retry


def test_finish_unverified_adds_the_gap_once():
    result, report = verify_result(draft(), SOURCES, TOPICS)
    once = finish_unverified(result, report)
    twice = finish_unverified(once, report)
    assert [g["about"] for g in twice["gaps"]] == [UNVERIFIED_GAP]
    assert result["gaps"] == []


# ---------------------------------------------------------------- balance


def balance_draft(*sources):
    return {"measure": {"arguments_for": [claim(f"c{i}", "x", (s, "q")) for i, s in enumerate(sources)]}}


META = {
    "left_news": {"kind": "news", "lean": "lean_left"},
    "left_adv": {"kind": "advocacy", "lean": "left"},
    "center_news": {"kind": "news", "lean": "center"},
    "right_news": {"kind": "news", "lean": "right"},
    "unrated_news": {"kind": "news", "lean": "unrated"},
    "gov": {"kind": "official", "lean": "unrated"},
    "campaign_right": {"kind": "campaign", "lean": "right"},
}


def test_left_and_right_is_balanced():
    balance = compute_balance(balance_draft("left_news", "right_news"), META)
    assert balance == {"left": 1, "center": 0, "right": 1, "unrated": 0, "balanced": True, "note": None}


def test_center_and_one_side_is_balanced():
    assert compute_balance(balance_draft("center_news", "left_adv"), META)["balanced"] is True


def test_one_side_only_is_not_balanced_and_says_so():
    balance = compute_balance(balance_draft("left_news", "left_adv"), META)
    assert (balance["left"], balance["balanced"], balance["note"]) == (2, False, UNBALANCED_NOTE)


def test_center_alone_is_not_balanced():
    assert compute_balance(balance_draft("center_news"), META)["balanced"] is False


def test_official_campaign_and_unrated_sources_do_not_count():
    balance = compute_balance(balance_draft("left_news", "gov", "campaign_right", "unrated_news"), META)
    assert (balance["right"], balance["unrated"], balance["balanced"]) == (0, 1, False)


def test_each_source_counts_once():
    balance = compute_balance(balance_draft("left_news", "left_news", "right_news"), META)
    assert (balance["left"], balance["right"]) == (1, 1)


def test_only_contested_claims_count():
    result = {
        "measure": {
            "summary": [claim("c1", "x", ("right_news", "q"))],
            "arguments_for": [claim("c2", "x", ("left_news", "q"))],
            "supporters": [{"name": "P", "claims": [claim("c3", "x", ("center_news", "q"))]}],
        }
    }
    balance = compute_balance(result, META)
    assert (balance["left"], balance["center"], balance["right"]) == (1, 1, 0)


def test_candidate_positions_count_toward_balance():
    result = {"candidate": {"candidates": [{"positions": [{"claims": [claim("c1", "x", ("left_news", "q"), ("right_news", "q"))]}]}]}}
    assert compute_balance(result, META)["balanced"] is True


def test_unknown_source_meta_is_ignored():
    assert compute_balance(balance_draft("missing"), META)["unrated"] == 0


# ---------------------------------------------------------------- helpers


def test_survey_topic_ids_come_from_survey_content():
    ids = survey_topic_ids()
    assert len(ids) == 12
    assert {"taxes_spending", "immigration", "elections"} <= set(ids)


def test_run_sources_reads_snapshots_from_the_store(tmp_path):
    store = ResearchStore(tmp_path / "r.db")
    run_id = store.start_run("build", "co-2026-amendment-87", "p1", "m")
    page = FetchedPage(
        url="https://x.gov/bb.pdf", final_url="https://x.gov/bb.pdf", domain="x.gov", content_type="application/pdf",
        title="BB", outlet="x.gov", published_at=None, text=BLUE_BOOK,
    )
    store.register_source(run_id, store.save_page(page))
    sources = run_sources(store, run_id)
    assert sources == {"s1": BLUE_BOOK}
    result, report = verify_result({"measure": {"summary": [claim("c1", "x", GOOD_TAX)]}}, sources, TOPICS)
    assert report.kept_claims == 1
