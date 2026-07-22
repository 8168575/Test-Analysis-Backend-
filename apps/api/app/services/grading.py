from __future__ import annotations

import json

from pydantic import BaseModel, Field

from app.config import Settings


class GradeResult(BaseModel):
    awarded: float = Field(ge=0, le=3)
    feedback: str = Field(min_length=1, max_length=2000)
    confidence: float = Field(ge=0, le=1)
    rationale: str = Field(min_length=1, max_length=2000)


def grade_subjective(
    question: str, rubric: str, model_answer: str, response: str, settings: Settings
) -> GradeResult:
    if not settings.gemini_api_key:
        raise RuntimeError("Gemini grading is not configured")
    from google import genai
    from google.genai import types

    client = genai.Client(api_key=settings.gemini_api_key)
    prompt = f"""Grade the student response strictly from 0 to 3 marks.
Question: {question}
Rubric: {rubric}
Reference answer: {model_answer}
Student response: {response}
Return concise constructive feedback. Do not award negative marks."""
    result = client.models.generate_content(
        model=settings.gemini_model,
        contents=prompt,
        config=types.GenerateContentConfig(
            temperature=0,
            response_mime_type="application/json",
            response_schema=GradeResult,
        ),
    )
    if not result.text:
        raise RuntimeError("Gemini returned an empty grade")
    return GradeResult.model_validate(json.loads(result.text))
