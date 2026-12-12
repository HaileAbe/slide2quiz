import json
import re
from collections import Counter
from typing import Literal

from pydantic import BaseModel, Field
from google import genai
from google.genai import types


class QuizQuestion(BaseModel):
    question: str = Field(description="The practice question text")
    options: list[str] = Field(
        description="List of exactly 4 multiple-choice options"
    )
    correct_answer: str = Field(description="The exact string of the correct option")
    explanation: str = Field(description="Brief explanation quoting or referencing the slide content")
    slide_number: int = Field(description="The slide number where this factual answer is found")
    difficulty: Literal["Easy", "Medium", "Hard"] = Field(
        description="Question difficulty: Easy, Medium, or Hard"
    )

def generate_quiz_question(api_key: str, context: str) -> dict:
    """Sends retrieved slide context to Gemini with an enforced Pydantic JSON schema."""
    client = genai.Client(api_key=api_key)
    prompt = f"""You are an expert AI tutor. Based strictly on the following retrieved lecture slide context, generate 1 multiple-choice practice question with 4 options.

Retrieved Slide Context:
{context}
"""
    response = client.models.generate_content(
        model="gemini-3.8-flash",
        contents=prompt,
        config=types.GenerateContentConfig(
            response_mime_type="application/json",
            response_schema=QuizQuestion,
            temperature=0.0,
        )
    )
    return json.loads(response.text)

class QuizDeck(BaseModel):
    questions: list[QuizQuestion] = Field(description="List of multiple-choice practice questions")


def generate_quiz_deck(api_key: str, context: str, num_questions: int) -> dict:
    """Generate a balanced, structured quiz deck grounded in retrieved slides."""
    if not 10 <= num_questions <= 20:
        raise ValueError("Quiz decks must contain between 10 and 20 questions.")
    if not context.strip():
        raise ValueError("No slide text was retrieved; cannot generate a grounded quiz.")

    levels = ("Easy", "Medium", "Hard")
    base_count, extra_count = divmod(num_questions, len(levels))
    distribution = {
        level: base_count + (index < extra_count)
        for index, level in enumerate(levels)
    }
    distribution_text = ", ".join(
        f"{level}: {count}" for level, count in distribution.items()
    )

    client = genai.Client(api_key=api_key)
    prompt = f"""You are an expert AI tutor. Based strictly on the following retrieved lecture slide context, generate exactly {num_questions} distinct multiple-choice practice questions.

Difficulty distribution: {distribution_text}.
Use Easy questions for recall of explicit facts, Medium questions for explanation or application, and Hard questions for analysis or combining concepts. Vary question topics and phrasing; do not repeat the same fact.
Each question must have exactly 4 distinct options, one correct answer matching an option exactly, a brief evidence-based explanation, the source slide number, and a difficulty of Easy, Medium, or Hard. Do not invent facts or cite slides absent from the context.

Retrieved Slide Context:
{context}
"""
    response = client.models.generate_content(
        model="gemini-3.8-flash",
        contents=prompt,
        config=types.GenerateContentConfig(
            response_mime_type="application/json",
            response_schema=QuizDeck,
            temperature=0.4,
        )
    )
    if not response.text:
        raise ValueError("Gemini returned an empty quiz response.")

    deck = QuizDeck.model_validate_json(response.text)
    if len(deck.questions) != num_questions:
        raise ValueError(
            f"Gemini returned {len(deck.questions)} questions; "
            f"{num_questions} were requested."
        )

    available_slide_numbers = {
        int(number) for number in re.findall(r"--- Slide (\d+) ---", context)
    }
    for index, question in enumerate(deck.questions, start=1):
        if not question.question.strip() or not question.explanation.strip():
            raise ValueError(f"Question {index} is missing text or an explanation.")
        if (
            len(question.options) != 4
            or any(not option.strip() for option in question.options)
            or len({option.strip().casefold() for option in question.options}) != 4
        ):
            raise ValueError(
                f"Question {index} must have exactly four distinct, non-empty options."
            )
        if question.correct_answer not in question.options:
            raise ValueError(
                f"Question {index} correct answer is not one of its options."
            )
        if question.slide_number not in available_slide_numbers:
            raise ValueError(
                f"Question {index} cites slide {question.slide_number}, "
                "which was not included in the retrieved context."
            )

    actual_distribution = Counter(question.difficulty for question in deck.questions)
    if any(
        actual_distribution.get(level, 0) != expected_count
        for level, expected_count in distribution.items()
    ):
        raise ValueError(
            "Gemini returned an unexpected difficulty distribution; "
            "please generate the quiz again."
        )

    return deck.model_dump()