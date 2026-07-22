from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from typing import Annotated, Literal

from pydantic import BaseModel, Field, model_validator


class QuestionType(StrEnum):
    MCQ = "mcq"
    MSQ = "msq"
    TITA = "tita"
    SUBJECTIVE = "subjective"


class Difficulty(StrEnum):
    EASY = "easy"
    MEDIUM = "medium"
    HARD = "hard"


class McqScoring(BaseModel):
    kind: Literal["mcq"] = "mcq"
    correct_marks: float = 3
    wrong_marks: float = -1
    unanswered_marks: float = 0


class MsqScoring(BaseModel):
    kind: Literal["msq_exact"] = "msq_exact"
    correct_marks: Literal[3] = 3
    wrong_marks: Literal[-1] = -1
    incomplete_marks: Literal[0] = 0
    unanswered_marks: Literal[0] = 0


class TitaScoring(BaseModel):
    kind: Literal["tita"] = "tita"
    correct_marks: Literal[3] = 3
    wrong_marks: Literal[0] = 0
    unanswered_marks: Literal[0] = 0
    tolerance: float = Field(default=0, ge=0)


class SubjectiveScoring(BaseModel):
    kind: Literal["subjective"] = "subjective"
    maximum_marks: Literal[3] = 3
    minimum_marks: Literal[0] = 0


ScoringPolicy = Annotated[
    McqScoring | MsqScoring | TitaScoring | SubjectiveScoring,
    Field(discriminator="kind"),
]


class Option(BaseModel):
    id: str = Field(min_length=1, max_length=10)
    text: str = Field(min_length=1, max_length=2000)


class QuestionVersion(BaseModel):
    id: str
    question_id: str
    version: int = Field(ge=1)
    type: QuestionType
    text: str = Field(min_length=1, max_length=20000)
    options: list[Option] = Field(default_factory=list, max_length=10)
    correct_option_ids: list[str] = Field(default_factory=list)
    numerical_answer: float | None = None
    numerical_min: float | None = None
    numerical_max: float | None = None
    rubric: str | None = Field(default=None, max_length=10000)
    model_answer: str | None = Field(default=None, max_length=20000)
    scoring: ScoringPolicy
    topic: str = Field(default="General", max_length=120)
    subtopic: str | None = Field(default=None, max_length=120)
    difficulty: Difficulty = Difficulty.MEDIUM
    section: str = Field(default="General", max_length=120)
    passage_id: str | None = None
    passage_text: str | None = Field(default=None, max_length=50000)
    explanation: str | None = Field(default=None, max_length=20000)
    source_reference: str | None = Field(default=None, max_length=500)

    @model_validator(mode="after")
    def validate_type_contract(self) -> QuestionVersion:
        option_ids = {option.id for option in self.options}
        if self.type in (QuestionType.MCQ, QuestionType.MSQ):
            if len(self.options) < 2:
                raise ValueError("option questions require at least two options")
            if not self.correct_option_ids or not set(self.correct_option_ids) <= option_ids:
                raise ValueError("correct options must reference available options")
        if self.type == QuestionType.MCQ and len(self.correct_option_ids) != 1:
            raise ValueError("MCQ requires exactly one correct option")
        if self.type == QuestionType.TITA:
            has_exact = self.numerical_answer is not None
            has_range = self.numerical_min is not None and self.numerical_max is not None
            if not has_exact and not has_range:
                raise ValueError("TITA requires an exact answer or numeric range")
            if has_range and self.numerical_min > self.numerical_max:  # type: ignore[operator]
                raise ValueError("TITA minimum cannot exceed its maximum")
        if self.type == QuestionType.SUBJECTIVE and not self.rubric:
            raise ValueError("subjective questions require a rubric")
        expected_kind = {
            QuestionType.MCQ: "mcq",
            QuestionType.MSQ: "msq_exact",
            QuestionType.TITA: "tita",
            QuestionType.SUBJECTIVE: "subjective",
        }[self.type]
        if self.scoring.kind != expected_kind:
            raise ValueError("scoring policy does not match question type")
        return self


class QuestionSnapshot(QuestionVersion):
    """Immutable question copy stored with an attempt."""


class AnswerValue(BaseModel):
    selected_option_ids: list[str] = Field(default_factory=list)
    numerical_value: float | None = None
    subjective_text: str | None = Field(default=None, max_length=50000)

    def is_empty(self) -> bool:
        return (
            not self.selected_option_ids
            and self.numerical_value is None
            and not self.subjective_text
        )


class ScoreLine(BaseModel):
    question_id: str
    awarded: float
    maximum: float
    state: Literal["correct", "incorrect", "partial", "unanswered", "pending"]
    negative_marks: float = 0


class AttemptStatus(StrEnum):
    ACTIVE = "active"
    SUBMITTED = "submitted"
    GRADING = "grading"
    COMPLETED = "completed"
    EXPIRED = "expired"


class AttemptSnapshot(BaseModel):
    id: str
    user_id: str
    mock_id: str
    mock_version: int
    title: str
    questions: list[QuestionSnapshot]
    started_at: datetime
    deadline_at: datetime
    status: AttemptStatus = AttemptStatus.ACTIVE
    revision: int = 0
    is_offline: bool = False
    is_verified: bool = True
