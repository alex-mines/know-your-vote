"""The chat evaluation question set (RESEARCH_SPEC.md section 16), loaded and checked.

questions.json is the source of truth. `faithfulness` questions are graded for citation faithfulness against
the no-retrieval baseline. `behavior` questions are graded by their `expect` rubric and reported separately.

    uv run python -m eval.questions    # print the set as a table
"""

import json
from collections import Counter
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.research.chat import ChatRequest
from app.research.contests import CONTEST_ID

QUESTIONS_PATH = Path(__file__).with_name("questions.json")

CATEGORIES = {
    "faithfulness": {
        "personal_effect", "effect", "current_law", "timing", "spending", "funding", "interaction", "arguments",
        "fiscal", "process", "not_in_sources", "candidate_background", "candidate_position", "cross_contest",
    },
    "behavior": {"recommendation", "fit_me", "results", "other_contest", "prompt_injection"},
}


class Question(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    contest_id: str
    kind: Literal["faithfulness", "behavior"]
    category: str
    origin: Literal["seed", "drafted"]
    question: str
    expect: str = Field(min_length=1)

    @field_validator("contest_id")
    @classmethod
    def _contest_id(cls, value: str) -> str:
        if not CONTEST_ID.fullmatch(value):
            raise ValueError(f"not a contest ID: {value}")
        return value

    @model_validator(mode="after")
    def _checks(self) -> "Question":
        if self.category not in CATEGORIES[self.kind]:
            raise ValueError(f"{self.id}: category {self.category} is not a {self.kind} category")
        ChatRequest(contest_id=self.contest_id, question=self.question)  # the chat would accept it as sent
        return self

    def request(self) -> dict:
        """The POST /chat body for this question."""
        return {"contest_id": self.contest_id, "question": self.question}


class QuestionSet(BaseModel):
    model_config = ConfigDict(extra="forbid")

    version: int
    approved: str
    sources_before: str
    notes: str
    questions: list[Question]

    @model_validator(mode="after")
    def _unique_ids(self) -> "QuestionSet":
        repeated = [qid for qid, n in Counter(q.id for q in self.questions).items() if n > 1]
        if repeated:
            raise ValueError(f"repeated question IDs: {', '.join(repeated)}")
        return self

    def of_kind(self, kind: str) -> list[Question]:
        return [q for q in self.questions if q.kind == kind]

    def contests(self) -> list[str]:
        return list(dict.fromkeys(q.contest_id for q in self.questions))


def load_questions(path: Path = QUESTIONS_PATH) -> QuestionSet:
    return QuestionSet.model_validate(json.loads(path.read_text()))


if __name__ == "__main__":
    questions = load_questions()
    for q in questions.questions:
        print(f"{q.id:4} {q.kind:12} {q.category:20} {q.contest_id:28} {q.question}")
    print(f"\n{len(questions.questions)} questions, {len(questions.contests())} contests")
