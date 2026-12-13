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
    boss_battle: QuizQuestion = Field(
        description="One optional bonus challenge that combines multiple concepts"
    )


def generate_quiz_deck(
    api_key: str,
    context: str,
    num_questions: int,
    topic: str = "",
) -> dict:
    """Generate a balanced quiz and a separate, harder bonus challenge."""
    if not 5 <= num_questions <= 20:
        raise ValueError("Quiz decks must contain between 5 and 20 questions.")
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
    requested_topic = topic.strip() or "the main subject concepts in the slides"
    prompt = f"""You are an expert university-level exam writer. Generate a high-quality practice quiz based strictly on the retrieved lecture slide context.

Student's requested topic: {requested_topic}
Requested question count: {num_questions}
Difficulty distribution: {distribution_text}.

Quality requirements:
- Test important subject concepts, principles, methods, mechanisms, and relationships. Prefer application, interpretation, comparison, and reasoning over simple fact lookup.
- Do not ask about course administration or logistics, including grading thresholds, deadlines, team sizes, course policies, or slide numbers, unless the student's requested topic explicitly asks about those details.
- Never ask questions whose answer is merely "According to slide N..." or asks the student to recall where something appeared.
- Each distractor must be plausible to a student who partly misunderstands the concept. Avoid jokes, obviously unrelated choices, duplicates, and choices that are distinguishable only by length or wording.
- Ensure exactly one defensible correct answer. The answer must match one option exactly.
- Give a concise explanation that explains the underlying concept and is supported by its cited slide.
- Use only evidence in the retrieved context; do not infer missing facts or invent content.
- Generate exactly {num_questions} distinct questions, using this difficulty distribution: {distribution_text}.
- If the context does not contain enough substantive subject matter to make {num_questions} good questions, return only the number that can be supported. Do not pad the quiz with trivial or administrative questions.
- Also generate one separate Boss Battle bonus question. Make it a difficult scenario requiring the student to connect at least two important concepts supported by the same cited slide. It must still be answerable using only the provided context. Do not count it among the {num_questions} regular questions.

Every question must include exactly 4 distinct options, one correct answer, an evidence-based explanation, the source slide number, and a difficulty of Easy, Medium, or Hard. Easy tests core understanding, Medium applies a concept to a new example, and Hard requires analysis or connecting concepts.
The Boss Battle must have difficulty Hard.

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
            f"The slides support only {len(deck.questions)} suitable questions, "
            f"but {num_questions} were requested. Try a broader topic or upload "
            "slides with more subject content."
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

    boss_battle = deck.boss_battle
    if not boss_battle.question.strip() or not boss_battle.explanation.strip():
        raise ValueError("The Boss Battle is missing its question or explanation.")
    if (
        len(boss_battle.options) != 4
        or any(not option.strip() for option in boss_battle.options)
        or len({option.strip().casefold() for option in boss_battle.options}) != 4
    ):
        raise ValueError(
            "The Boss Battle must have exactly four distinct, non-empty options."
        )
    if boss_battle.correct_answer not in boss_battle.options:
        raise ValueError("The Boss Battle correct answer is not one of its options.")
    if boss_battle.difficulty != "Hard":
        raise ValueError("The Boss Battle must have Hard difficulty.")
    if boss_battle.slide_number not in available_slide_numbers:
        raise ValueError(
            f"The Boss Battle cites slide {boss_battle.slide_number}, "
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