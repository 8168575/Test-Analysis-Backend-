from app.domain.models import (
    AnswerValue,
    McqScoring,
    MsqScoring,
    Option,
    QuestionSnapshot,
    QuestionType,
    SubjectiveScoring,
    TitaScoring,
)
from app.domain.scoring import apply_subjective_grade, score_objective


def question(kind: QuestionType, scoring, **updates):  # type: ignore[no-untyped-def]
    base = {
        "id": "q1-v1",
        "question_id": "q1",
        "version": 1,
        "type": kind,
        "text": "Test question?",
        "scoring": scoring,
        "topic": "Test",
        "section": "General",
    }
    base.update(updates)
    return QuestionSnapshot.model_validate(base)


def test_default_and_overridden_mcq_scoring() -> None:
    q = question(
        QuestionType.MCQ,
        McqScoring(),
        options=[Option(id="A", text="Wrong"), Option(id="B", text="Right")],
        correct_option_ids=["B"],
    )
    assert score_objective(q, AnswerValue(selected_option_ids=["B"])).awarded == 3
    assert score_objective(q, AnswerValue(selected_option_ids=["A"])).awarded == -1
    assert score_objective(q, None).awarded == 0
    assert score_objective(q, AnswerValue()).state == "unanswered"
    overridden = q.model_copy(update={"scoring": McqScoring(correct_marks=4, wrong_marks=-2)})
    assert score_objective(overridden, AnswerValue(selected_option_ids=["B"])).awarded == 4
    assert score_objective(overridden, AnswerValue(selected_option_ids=["A"])).awarded == -2


def test_msq_exact_incomplete_and_wrong_selection() -> None:
    q = question(
        QuestionType.MSQ,
        MsqScoring(),
        options=[Option(id=x, text=x) for x in "ABCD"],
        correct_option_ids=["A", "B", "D"],
    )
    assert score_objective(q, AnswerValue(selected_option_ids=["A", "B", "D"])).awarded == 3
    incomplete = score_objective(q, AnswerValue(selected_option_ids=["A", "B"]))
    assert incomplete.awarded == 0 and incomplete.state == "partial"
    wrong = score_objective(q, AnswerValue(selected_option_ids=["A", "C"]))
    assert wrong.awarded == -1 and wrong.negative_marks == 1
    assert score_objective(q, AnswerValue()).state == "unanswered"


def test_tita_tolerance_and_no_negative_marks() -> None:
    q = question(QuestionType.TITA, TitaScoring(tolerance=0.01), numerical_answer=12.5)
    assert score_objective(q, AnswerValue(numerical_value=12.509)).awarded == 3
    wrong = score_objective(q, AnswerValue(numerical_value=12.52))
    assert wrong.awarded == 0 and wrong.negative_marks == 0
    malformed = score_objective(q, AnswerValue(numerical_value=float("nan")))
    assert malformed.awarded == 0
    ranged = question(
        QuestionType.TITA,
        TitaScoring(tolerance=0.1),
        numerical_min=10,
        numerical_max=12,
    )
    assert score_objective(ranged, AnswerValue(numerical_value=12.05)).awarded == 3
    assert score_objective(ranged, AnswerValue(numerical_value=12.2)).awarded == 0


def test_subjective_is_pending_and_grade_is_bounded() -> None:
    q = question(QuestionType.SUBJECTIVE, SubjectiveScoring(), rubric="Award for key concepts")
    line = score_objective(q, AnswerValue(subjective_text="A considered answer"))
    assert line.state == "pending"
    assert apply_subjective_grade(line, 7).awarded == 3
    assert apply_subjective_grade(line, -1).awarded == 0
