import copy
import json

import pytest

from app.research.lean import (
    DEFAULT_PATH,
    KINDS,
    LEANS,
    NO_PROVENANCE,
    UNRATED,
    LeanTable,
    LeanTableError,
    default_table,
    get_source_lean,
    parent_domains,
    split_target,
)
from app.research.verify import compute_balance

RATING = "https://www.allsides.com/news-source/"

DATA = {
    "checked": "2026-11-12",
    "attribution": "AllSides Media Bias Ratings by AllSides.com are licensed under CC BY-NC 4.0.",
    "entries": [
        {"domain": "gov", "kind": "official"},
        {"domain": "state.co.us", "kind": "official"},
        {"domain": "leftnews.com", "outlet": "Left News", "kind": "news", "lean": "left",
         "provenance": "allsides", "rating_url": RATING + "left-news"},
        {"domain": "rightnews.com", "outlet": "Right News", "kind": "news", "lean": "lean_right",
         "provenance": "allsides", "rating_url": RATING + "right-news", "checked": "2026-10-01"},
        {"domain": "paper.com", "outlet": "Paper (News)", "kind": "news", "lean": "center",
         "provenance": "allsides", "rating_url": RATING + "paper-news",
         "sections": [{"segments": ["opinion", "opinions"], "outlet": "Paper (Opinion)", "lean": "right",
                       "rating_url": RATING + "paper-opinion"}]},
        {"domain": "portal.com", "outlet": "Portal", "kind": "news", "lean": "lean_left",
         "provenance": "allsides", "rating_url": RATING + "portal"},
        {"domain": "money.portal.com", "outlet": "Portal Money", "kind": "news", "lean": "center",
         "provenance": "allsides", "rating_url": RATING + "portal-money"},
        {"domain": "localnews.com", "outlet": "Local News", "kind": "news", "note": "Not rated."},
        {"domain": "thinktank.org", "outlet": "Think Tank", "kind": "advocacy"},
    ],
}


@pytest.fixture
def table():
    return LeanTable(DATA)


def with_entry(**entry):
    data = copy.deepcopy(DATA)
    data["entries"].append(entry)
    return data


# ---------------------------------------------------------------- input parsing


@pytest.mark.parametrize(
    "value, host, segments",
    [
        ("leftnews.com", "leftnews.com", []),
        ("https://www.LeftNews.com/2026/opinion/x.html", "www.leftnews.com", ["2026", "opinion", "x.html"]),
        ("http://leftnews.com:8080/a", "leftnews.com", ["a"]),
        ("leftnews.com/a/b", "leftnews.com", ["a", "b"]),
        ("  leftnews.com.  ", "leftnews.com", []),
        ("https://user:pw@leftnews.com/", "leftnews.com", []),
    ],
)
def test_split_target(value, host, segments):
    assert split_target(value) == (host, segments)


@pytest.mark.parametrize("value", ["", "   ", "http://", "http://[::1]/", "bad host.com", "-x.com", "http://[bad"])
def test_split_target_rejects_unusable_hosts(value):
    assert split_target(value) == ("", [])


def test_parent_domains_most_specific_first():
    assert parent_domains("a.b.example.com") == ["a.b.example.com", "b.example.com", "example.com", "com"]


# ---------------------------------------------------------------- lookup


def test_exact_match_returns_rating_with_provenance(table):
    info = table.lookup("leftnews.com")
    assert (info.matched, info.outlet, info.kind, info.lean) == ("leftnews.com", "Left News", "news", "left")
    assert info.provenance == "AllSides, checked 2026-11-12"
    assert info.rating_url == RATING + "left-news"


def test_subdomain_falls_back_to_parent(table):
    info = table.lookup("https://www.leftnews.com/story")
    assert info.domain == "www.leftnews.com"
    assert info.matched == "leftnews.com"
    assert info.lean == "left"


def test_most_specific_entry_wins(table):
    assert table.lookup("https://money.portal.com/x").lean == "center"
    assert table.lookup("https://news.portal.com/x").lean == "lean_left"
    assert table.lookup("https://a.money.portal.com/x").matched == "money.portal.com"


def test_entry_checked_date_overrides_file_date(table):
    assert table.lookup("rightnews.com").provenance == "AllSides, checked 2026-10-01"


def test_unknown_domain_is_unrated_with_no_kind(table):
    info = table.lookup("https://example.com/a")
    assert (info.domain, info.matched, info.kind, info.lean, info.provenance) == (
        "example.com", None, None, UNRATED, NO_PROVENANCE)


def test_unusable_input_is_unrated(table):
    info = table.lookup("not a url")
    assert (info.domain, info.kind, info.lean) == ("", None, UNRATED)


@pytest.mark.parametrize("host", ["leg.colorado.gov", "www.sos.state.co.us", "hickenlooper.senate.gov", "gov"])
def test_official_suffixes(table, host):
    info = table.lookup(host)
    assert (info.kind, info.lean, info.provenance) == ("official", UNRATED, NO_PROVENANCE)


@pytest.mark.parametrize("host", ["evilgov.com", "gov.evil.com", "state.co.us.evil.com", "notstate.co.us", "co.us"])
def test_official_suffixes_match_whole_labels_only(table, host):
    assert table.lookup(host).kind is None


@pytest.mark.parametrize("host", ["leftnews.com.evil.com", "evilleftnews.com", "leftnews.co"])
def test_lookalike_domains_do_not_inherit_ratings(table, host):
    assert table.lookup(host).lean == UNRATED


def test_kind_without_rating_is_unrated(table):
    info = table.lookup("localnews.com")
    assert (info.kind, info.lean, info.provenance) == ("news", UNRATED, NO_PROVENANCE)


def test_section_rating_by_path_segment(table):
    info = table.lookup("https://www.paper.com/2026/10/01/opinion/column.html")
    assert (info.outlet, info.lean, info.rating_url) == ("Paper (Opinion)", "right", RATING + "paper-opinion")
    assert table.lookup("https://paper.com/opinions/").lean == "right"
    assert info.provenance == "AllSides, checked 2026-11-12"


def test_section_needs_a_whole_segment(table):
    assert table.lookup("https://paper.com/2026/opinionated-headline").lean == "center"
    assert table.lookup("https://paper.com/news/opinion-polls-x").lean == "center"
    assert table.lookup("https://paper.com/?section=opinion").lean == "center"


def test_section_segments_are_case_insensitive(table):
    assert table.lookup("https://paper.com/Opinion/x").lean == "right"


def test_bare_domain_gets_the_main_rating(table):
    assert table.lookup("paper.com").outlet == "Paper (News)"


def test_for_model_shape(table):
    assert table.lookup("https://www.paper.com/opinion/x").for_model() == {
        "domain": "www.paper.com",
        "outlet": "Paper (Opinion)",
        "kind": "news",
        "lean": "right",
        "provenance": "AllSides, checked 2026-11-12",
    }


# ---------------------------------------------------------------- source_meta and balance


def test_table_kind_wins_over_model_kind(table):
    assert table.source_meta("https://leftnews.com/a", "official") == {"kind": "news", "lean": "left"}
    assert table.source_meta("https://thinktank.org/a", "news") == {"kind": "advocacy", "lean": UNRATED}


def test_unknown_domain_keeps_model_kind_but_stays_unrated(table):
    assert table.source_meta("https://blog.example/a", "news") == {"kind": "news", "lean": UNRATED}
    assert table.source_meta("https://blog.example/a", "made_up") == {"kind": "other", "lean": UNRATED}
    assert table.source_meta("https://blog.example/a") == {"kind": "other", "lean": UNRATED}


def test_balance_from_table_meta(table):
    urls = {"s1": "https://leftnews.com/a", "s2": "https://rightnews.com/b", "s3": "https://blog.example/c"}
    meta = {sid: table.source_meta(url, "news") for sid, url in urls.items()}
    claim = lambda i, sid: {"id": f"c{i}", "text": "x", "citations": [{"source_id": sid, "quote": "q"}]}  # noqa: E731
    result = {"measure": {"arguments_for": [claim(1, "s1"), claim(3, "s3")], "arguments_against": [claim(2, "s2")]}}
    balance = compute_balance(result, meta)
    assert (balance["left"], balance["right"], balance["unrated"], balance["balanced"]) == (1, 1, 1, True)


# ---------------------------------------------------------------- validation


@pytest.mark.parametrize(
    "entry, message",
    [
        ({"domain": "Bad.com", "kind": "news"}, "bad domain"),
        ({"domain": "https://x.com", "kind": "news"}, "bad domain"),
        ({"domain": "leftnews.com", "kind": "news"}, "duplicate"),
        ({"domain": "x.com", "kind": "blog"}, "kind"),
        ({"domain": "x.com"}, "kind"),
        ({"domain": "x.com", "kind": "news", "lean": "far_left"}, "lean must be"),
        ({"domain": "x.com", "kind": "news", "lean": "left"}, "needs provenance"),
        ({"domain": "x.com", "kind": "news", "provenance": "allsides", "rating_url": RATING + "x"}, "needs provenance"),
        ({"domain": "x.com", "kind": "news", "lean": "left", "provenance": "mbfc"}, "provenance must be"),
        ({"domain": "x.com", "kind": "news", "lean": "left", "provenance": "allsides"}, "rating_url"),
        ({"domain": "x.com", "kind": "news", "lean": "left", "provenance": "allsides",
          "rating_url": "https://mediabiasfactcheck.com/x"}, "rating_url"),
        ({"domain": "x.com", "kind": "news", "sections": [{"segments": ["opinion"], "lean": "left",
                                                           "rating_url": RATING + "x"}]}, "only rated"),
        ({"domain": "x.com", "kind": "news", "lean": "left", "provenance": "allsides", "rating_url": RATING + "x",
          "sections": [{"segments": ["Opinion"], "lean": "left", "rating_url": RATING + "y"}]}, "segments"),
        ({"domain": "x.com", "kind": "news", "lean": "left", "provenance": "allsides", "rating_url": RATING + "x",
          "sections": [{"segments": [], "lean": "left", "rating_url": RATING + "y"}]}, "segments"),
        ({"domain": "x.com", "kind": "news", "lean": "left", "provenance": "allsides", "rating_url": RATING + "x",
          "sections": [{"segments": ["a/b"], "lean": "left", "rating_url": RATING + "y"}]}, "segments"),
        ({"domain": "x.com", "kind": "news", "lean": "left", "provenance": "allsides", "rating_url": RATING + "x",
          "sections": [{"segments": ["opinion"], "lean": "unrated", "rating_url": RATING + "y"}]}, "section lean"),
        ({"domain": "x.com", "kind": "news", "lean": "left", "provenance": "allsides", "rating_url": RATING + "x",
          "sections": [{"segments": ["opinion"], "lean": "right"}]}, "rating_url"),
    ],
)
def test_validation_rejects_bad_entries(entry, message):
    with pytest.raises(LeanTableError, match=message):
        LeanTable(with_entry(**entry))


@pytest.mark.parametrize("checked", [None, "", "Nov 12 2026", 20261112])
def test_validation_requires_checked_date(checked):
    data = copy.deepcopy(DATA)
    data["checked"] = checked
    with pytest.raises(LeanTableError, match="checked"):
        LeanTable(data)


def test_allsides_ratings_require_attribution():
    data = copy.deepcopy(DATA)
    data["attribution"] = ""
    with pytest.raises(LeanTableError, match="attribution"):
        LeanTable(data)
    unrated_only = {"checked": "2026-11-12", "entries": [{"domain": "gov", "kind": "official"}]}
    assert len(LeanTable(unrated_only)) == 1


def test_load_from_env_path(tmp_path, monkeypatch):
    path = tmp_path / "lean.json"
    path.write_text(json.dumps(DATA))
    monkeypatch.setenv("KYV_SOURCE_LEAN_PATH", str(path))
    assert len(LeanTable.load()) == len(DATA["entries"])


# ---------------------------------------------------------------- the shipped table


def test_shipped_table_loads():
    raw = json.loads(DEFAULT_PATH.read_text(encoding="utf-8"))
    table = LeanTable(raw)
    assert len(table) == len(raw["entries"]) > 100
    assert "Creative Commons Attribution-NonCommercial 4.0" in table.attribution
    assert table.attribution_url.startswith("https://www.allsides.com/")


def test_shipped_table_uses_only_allsides_or_no_rating():
    raw = json.loads(DEFAULT_PATH.read_text(encoding="utf-8"))
    for entry in raw["entries"]:
        assert entry.get("kind") in KINDS
        assert entry.get("lean", UNRATED) in LEANS
        assert entry.get("provenance", NO_PROVENANCE) in ("allsides", NO_PROVENANCE)


@pytest.mark.parametrize(
    "target, kind, lean",
    [
        ("https://coloradosun.com/2026/10/01/amendment-81/", "news", "lean_left"),
        ("https://www.denverpost.com/2026/10/x/", "news", "center"),
        ("https://www.cpr.org/2026/10/x/", "news", UNRATED),
        ("https://leg.colorado.gov/bills", "official", UNRATED),
        ("https://www.coloradosos.gov/pubs/elections", "official", UNRATED),
        ("https://myctbl.cde.state.co.us/x", "official", UNRATED),
        ("https://www.denvergov.org/x", "official", UNRATED),
        ("https://ballotpedia.org/Colorado", "nonpartisan_reference", "center"),
        ("https://en.wikipedia.org/wiki/Colorado", "nonpartisan_reference", UNRATED),
        ("https://www.nytimes.com/2026/10/01/opinion/x.html", "news", "left"),
        ("https://www.nytimes.com/2026/10/01/us/politics/x.html", "news", "lean_left"),
        ("https://www.wsj.com/opinion/x", "news", "lean_right"),
        ("https://finance.yahoo.com/news/x", "news", "center"),
        ("https://www.facebook.com/somecampaign", "other", UNRATED),
        ("https://www.i2i.org/x", "advocacy", UNRATED),
        ("https://unknown-blog.example/x", None, UNRATED),
    ],
)
def test_shipped_table_known_domains(target, kind, lean):
    info = default_table().lookup(target)
    assert (info.kind, info.lean) == (kind, lean)


def test_get_source_lean_tool():
    assert get_source_lean("https://www.coloradonewsline.com/x") == {
        "domain": "www.coloradonewsline.com",
        "outlet": "Colorado Newsline",
        "kind": "news",
        "lean": "center",
        "provenance": "AllSides, checked 2026-11-12",
    }
