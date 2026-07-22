from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from pymongo.asynchronous.database import AsyncDatabase


async def seed_demo_data(db: AsyncDatabase[Any]) -> None:
    if await db.mocks.count_documents({}) > 0:
        return
    now = datetime.now(UTC)
    questions = [
        {
            "id": "q-demo-1",
            "question_id": "q-demo-1",
            "version": 1,
            "type": "mcq",
            "text": "If x + 5 = 12, what is the value of x?",
            "options": [
                {"id": "A", "text": "5"},
                {"id": "B", "text": "7"},
                {"id": "C", "text": "12"},
                {"id": "D", "text": "17"},
            ],
            "correct_option_ids": ["B"],
            "scoring": {
                "kind": "mcq",
                "correct_marks": 3,
                "wrong_marks": -1,
                "unanswered_marks": 0,
            },
            "topic": "Algebra",
            "difficulty": "easy",
            "section": "Quantitative Aptitude",
            "explanation": "Subtract 5 from both sides to get x = 7.",
        },
        {
            "id": "q-demo-2",
            "question_id": "q-demo-2",
            "version": 1,
            "type": "msq",
            "text": "Select all prime numbers.",
            "options": [
                {"id": "A", "text": "2"},
                {"id": "B", "text": "3"},
                {"id": "C", "text": "4"},
                {"id": "D", "text": "5"},
            ],
            "correct_option_ids": ["A", "B", "D"],
            "scoring": {
                "kind": "msq_exact",
                "correct_marks": 3,
                "wrong_marks": -1,
                "incomplete_marks": 0,
                "unanswered_marks": 0,
            },
            "topic": "Number System",
            "difficulty": "medium",
            "section": "Quantitative Aptitude",
            "explanation": "2, 3 and 5 have exactly two positive factors.",
        },
        {
            "id": "q-demo-3",
            "question_id": "q-demo-3",
            "version": 1,
            "type": "tita",
            "text": "What is 15% of 200?",
            "options": [],
            "correct_option_ids": [],
            "numerical_answer": 30,
            "scoring": {
                "kind": "tita",
                "correct_marks": 3,
                "wrong_marks": 0,
                "unanswered_marks": 0,
                "tolerance": 0,
            },
            "topic": "Percentages",
            "difficulty": "easy",
            "section": "Quantitative Aptitude",
            "explanation": "0.15 × 200 = 30.",
        },
        {
            "id": "q-demo-4",
            "question_id": "q-demo-4",
            "version": 1,
            "type": "subjective",
            "text": "Explain why regular revision improves long-term retention.",
            "options": [],
            "correct_option_ids": [],
            "rubric": (
                "Award up to 3 marks for explaining retrieval practice, spaced repetition, "
                "and memory consolidation."
            ),
            "model_answer": (
                "Regular spaced retrieval strengthens recall pathways and consolidates "
                "information in long-term memory."
            ),
            "scoring": {"kind": "subjective", "maximum_marks": 3, "minimum_marks": 0},
            "topic": "Learning Skills",
            "difficulty": "medium",
            "section": "Verbal Ability",
        },
    ]
    await db.question_versions.insert_many(questions)
    await db.questions.insert_many(
        [
            {
                "id": q["question_id"],
                "owner_id": "system",
                "current_version": 1,
                "type": q["type"],
                "topic": q["topic"],
                "difficulty": q["difficulty"],
                "status": "approved",
                "created_at": now,
            }
            for q in questions
        ]
    )
    mock = {
        "id": "mock-demo-1",
        "owner_id": "system",
        "title": "Demo Aptitude Mock",
        "description": "A short mixed-format mock covering all scoring rules.",
        "current_version": 1,
        "publication_status": "published",
        "visibility": "public",
        "created_at": now,
        "updated_at": now,
    }
    await db.mocks.insert_one(mock)
    await db.mock_versions.insert_one(
        {
            "id": "mock-demo-1-v1",
            "mock_id": "mock-demo-1",
            "version": 1,
            "title": mock["title"],
            "description": mock["description"],
            "duration_minutes": 20,
            "question_version_ids": [q["id"] for q in questions],
            "sections": [
                {
                    "name": "Quantitative Aptitude",
                    "question_ids": ["q-demo-1", "q-demo-2", "q-demo-3"],
                },
                {"name": "Verbal Ability", "question_ids": ["q-demo-4"]},
            ],
            "created_at": now,
        }
    )
