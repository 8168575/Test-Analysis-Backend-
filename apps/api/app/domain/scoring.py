from __future__ import annotations

import math

from app.domain.models import AnswerValue, QuestionSnapshot, QuestionType, ScoreLine


def maximum_marks(question: QuestionSnapshot) -> float:
    if question.type == QuestionType.SUBJECTIVE:
        return float(question.scoring.maximum_marks)  # type: ignore[union-attr]
    return float(question.scoring.correct_marks)  # type: ignore[union-attr]


def score_objective(question: QuestionSnapshot, answer: AnswerValue | None) -> ScoreLine:
    """Score an objective response from its immutable attempt snapshot."""
    maximum = maximum_marks(question)
    if answer is None or answer.is_empty():
        return ScoreLine(
            question_id=question.question_id,
            awarded=0,
            maximum=maximum,
            state="unanswered",
        )

    if question.type == QuestionType.SUBJECTIVE:
        return ScoreLine(
            question_id=question.question_id,
            awarded=0,
            maximum=maximum,
            state="pending",
        )

    if question.type == QuestionType.MCQ:
        selected = answer.selected_option_ids
        if len(selected) == 1 and selected[0] == question.correct_option_ids[0]:
            awarded = float(question.scoring.correct_marks)  # type: ignore[union-attr]
            return ScoreLine(
                question_id=question.question_id,
                awarded=awarded,
                maximum=maximum,
                state="correct",
            )
        awarded = float(question.scoring.wrong_marks)  # type: ignore[union-attr]
        return ScoreLine(
            question_id=question.question_id,
            awarded=awarded,
            maximum=maximum,
            state="incorrect",
            negative_marks=abs(min(awarded, 0)),
        )

    if question.type == QuestionType.MSQ:
        selected_set = set(answer.selected_option_ids)
        correct_set = set(question.correct_option_ids)
        if selected_set == correct_set:
            return ScoreLine(
                question_id=question.question_id,
                awarded=3,
                maximum=3,
                state="correct",
            )
        if selected_set - correct_set:
            return ScoreLine(
                question_id=question.question_id,
                awarded=-1,
                maximum=3,
                state="incorrect",
                negative_marks=1,
            )
        return ScoreLine(
            question_id=question.question_id,
            awarded=0,
            maximum=3,
            state="partial",
        )

    expected = question.numerical_answer
    actual = answer.numerical_value
    if actual is None or not math.isfinite(actual):
        return ScoreLine(
            question_id=question.question_id,
            awarded=0,
            maximum=3,
            state="incorrect",
        )
    tolerance = float(question.scoring.tolerance)  # type: ignore[union-attr]
    if expected is not None:
        is_correct = math.isclose(actual, expected, rel_tol=0, abs_tol=tolerance)
    else:
        lower = float(question.numerical_min) - tolerance  # type: ignore[arg-type]
        upper = float(question.numerical_max) + tolerance  # type: ignore[arg-type]
        is_correct = lower <= actual <= upper
    return ScoreLine(
        question_id=question.question_id,
        awarded=3 if is_correct else 0,
        maximum=3,
        state="correct" if is_correct else "incorrect",
    )


def apply_subjective_grade(line: ScoreLine, awarded: float) -> ScoreLine:
    bounded = max(0.0, min(line.maximum, awarded))
    return line.model_copy(
        update={
            "awarded": bounded,
            "state": "correct" if bounded == line.maximum else "partial",
        }
    )
