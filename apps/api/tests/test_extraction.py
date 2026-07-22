from app.services.extraction import parse_questions


def test_rule_parser_extracts_numbered_mcq() -> None:
    text = """1. What is two plus two?
A. Three
B. Four
C. Five
D. Six

2) Explain photosynthesis.
"""
    result = parse_questions(text)
    assert len(result) == 2
    assert result[0]["suggested_type"] == "mcq"
    assert result[0]["options"][1] == {"id": "B", "text": "Four"}
    assert result[0]["needs_review"] is True
    assert result[1]["suggested_type"] == "subjective"
