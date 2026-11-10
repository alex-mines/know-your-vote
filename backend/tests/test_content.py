from app.content import get_statement, load_content


def test_statement_count_and_ids_unique():
    statements = load_content()["statements"]
    assert len(statements) == 22
    assert len({s["id"] for s in statements}) == 22


def test_every_statement_has_topic_and_helper_text():
    content = load_content()
    topic_ids = {t["id"] for t in content["topics"]}
    for s in content["statements"]:
        assert s["topic_id"] in topic_ids
        assert s["plain_text"].strip()
        assert "Agree means" in s["meaning_note"]
        assert "Disagree means" in s["meaning_note"]


def test_direction_matches_topic_axis():
    content = load_content()
    axis_by_topic = {t["id"]: t["axis"] for t in content["topics"]}
    for s in content["statements"]:
        if axis_by_topic[s["topic_id"]] is None:
            assert s["direction"] == 0
        else:
            assert s["direction"] in (-1, 1)


def test_axis_topics_have_statements_in_both_directions():
    content = load_content()
    for topic in content["topics"]:
        if topic["axis"] is None:
            continue
        directions = {s["direction"] for s in content["statements"] if s["topic_id"] == topic["id"]}
        assert directions == {-1, 1}, topic["id"]


def test_get_statement():
    assert get_statement("s01")["topic_id"] == "taxes_spending"
    assert get_statement("nope") is None
