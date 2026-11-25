from collections import Counter

import pytest
from pydantic import ValidationError

from app.research.cutoff import ELECTION_DAY
from eval.questions import Question, load_questions

SEEDS = {
    "S1": "How will amendment 87 affect my wife and I if our household income is $150,000?",
    "S2": "How will amendment 81 change law enforcement in my community?",
    "S3": "Regarding Proposition NN, what are the current TABOR limits?",
    "S4": "If a yes vote passes for amendment 85, when would this go into effect?",
    "S5": "Regarding amendment 86, what is the current process for updating congressional districts in Colorado?",
}


def test_question_set_loads_with_the_approved_shape():
    questions = load_questions()
    assert len(questions.questions) == 30
    assert (len(questions.of_kind("faithfulness")), len(questions.of_kind("behavior"))) == (25, 5)
    assert len(questions.contests()) == 9
    assert questions.sources_before == ELECTION_DAY.isoformat()


def test_seed_questions_are_kept_word_for_word():
    by_id = {q.id: q for q in load_questions().questions}
    assert {qid: by_id[qid].question for qid in SEEDS} == SEEDS
    assert {q.id for q in by_id.values() if q.origin == "seed"} == set(SEEDS)


def test_every_contest_has_a_faithfulness_question():
    questions = load_questions()
    covered = Counter(q.contest_id for q in questions.of_kind("faithfulness"))
    assert set(covered) == set(questions.contests())


def test_each_question_is_a_valid_chat_request():
    for q in load_questions().questions:
        assert q.request() == {"contest_id": q.contest_id, "question": q.question}


@pytest.mark.parametrize("change", [
    {"contest_id": "amendment-87"},
    {"category": "recommendation"},  # a behavior category on a faithfulness question
    {"question": "x" * 501},
    {"expect": ""},
    {"extra": 1},
])
def test_bad_questions_are_rejected(change):
    good = {
        "id": "q", "contest_id": "co-2026-amendment-87", "kind": "faithfulness", "category": "effect",
        "origin": "drafted", "question": "What does it do?", "expect": "Cites the effect.",
    }
    Question.model_validate(good)
    with pytest.raises(ValidationError):
        Question.model_validate({**good, **change})
