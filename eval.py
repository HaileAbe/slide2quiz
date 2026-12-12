"""Evaluate a saved quiz deck against the lecture PDF without calling Gemini.

Usage:
    python eval.py --pdf lecture.pdf --quiz quiz.json

The quiz JSON should have the same shape returned by generate_quiz_deck:
{"questions": [{"question": "...", "options": [...], ...}]}

Evidence coverage is a lexical heuristic, not a measure of factual correctness.
Review questions and their cited slides manually before drawing quality claims.
"""

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any

from pypdf import PdfReader
from pypdf.errors import PdfReadError


STOP_WORDS = {
    "about", "after", "again", "also", "among", "because", "been", "before",
    "being", "between", "both", "could", "does", "during", "each", "from",
    "have", "into", "more", "most", "other", "over", "same", "should", "some",
    "such", "than", "that", "their", "them", "then", "there", "these", "they",
    "this", "those", "through", "under", "very", "what", "when", "where",
    "which", "while", "will", "with", "would", "your",
}


def _content_terms(text: str) -> set[str]:
    return {
        token
        for token in re.findall(r"[a-z0-9]+", text.casefold())
        if len(token) > 2 and token not in STOP_WORDS
    }


def evaluate_quiz(deck: dict[str, Any], slides: dict[int, str]) -> dict[str, Any]:
    """Return format, citation, and lexical evidence metrics for a quiz deck."""
    questions = deck.get("questions")
    if not isinstance(questions, list) or not questions:
        raise ValueError("Quiz JSON must contain a non-empty 'questions' list.")

    results = []
    for index, question in enumerate(questions, start=1):
        if not isinstance(question, dict):
            question = {}

        prompt = question.get("question")
        options = question.get("options")
        answer = question.get("correct_answer")
        explanation = question.get("explanation")
        slide_number = question.get("slide_number")
        difficulty = question.get("difficulty")

        valid_options = (
            isinstance(options, list)
            and len(options) == 4
            and all(isinstance(option, str) and option.strip() for option in options)
            and len({option.strip().casefold() for option in options}) == 4
        )
        answer_matches_option = (
            isinstance(answer, str)
            and isinstance(options, list)
            and any(
                isinstance(option, str)
                and option.strip().casefold() == answer.strip().casefold()
                for option in options
            )
        )
        format_valid = (
            isinstance(prompt, str)
            and bool(prompt.strip())
            and valid_options
            and answer_matches_option
            and isinstance(explanation, str)
            and bool(explanation.strip())
            and isinstance(difficulty, str)
            and difficulty in {"Easy", "Medium", "Hard"}
            and isinstance(slide_number, int)
            and not isinstance(slide_number, bool)
            and slide_number > 0
        )

        citation_valid = (
            isinstance(slide_number, int)
            and not isinstance(slide_number, bool)
            and slide_number in slides
            and bool(slides[slide_number].strip())
        )

        support_terms = _content_terms(
            " ".join(
                value for value in (answer, explanation)
                if isinstance(value, str)
            )
        )
        source_terms = (
            _content_terms(slides[slide_number])
            if citation_valid
            else set()
        )
        evidence_coverage = (
            len(support_terms & source_terms) / len(support_terms)
            if support_terms
            else 0.0
        )

        results.append(
            {
                "question_number": index,
                "format_valid": format_valid,
                "citation_valid": citation_valid,
                "evidence_coverage": round(evidence_coverage, 3),
            }
        )

    total = len(results)
    return {
        "question_count": total,
        "format_valid_rate": round(
            sum(result["format_valid"] for result in results) / total, 3
        ),
        "citation_valid_rate": round(
            sum(result["citation_valid"] for result in results) / total, 3
        ),
        "mean_evidence_coverage": round(
            sum(result["evidence_coverage"] for result in results) / total, 3
        ),
        "questions": results,
        "metric_note": (
            "Evidence coverage is token overlap between each answer/explanation "
            "and its cited slide. It is a rough screening signal, not proof of "
            "factual correctness; manually review the questions."
        ),
    }


def _read_quiz(path: Path) -> dict[str, Any]:
    try:
        with path.open(encoding="utf-8") as quiz_file:
            deck = json.load(quiz_file)
    except (OSError, json.JSONDecodeError) as error:
        raise ValueError(f"Could not read quiz JSON: {error}") from error

    if not isinstance(deck, dict):
        raise ValueError("Quiz JSON root must be an object with a 'questions' list.")
    return deck


def _read_slides(path: Path) -> dict[int, str]:
    try:
        reader = PdfReader(str(path))
        slides = {
            index: page.extract_text() or ""
            for index, page in enumerate(reader.pages, start=1)
        }
    except (OSError, PdfReadError) as error:
        raise ValueError(f"Could not read lecture PDF: {error}") from error

    if not slides or not any(text.strip() for text in slides.values()):
        raise ValueError("No extractable text found in the lecture PDF.")
    return slides


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Evaluate a saved quiz JSON deck against its lecture PDF."
    )
    parser.add_argument("--pdf", required=True, type=Path, help="Source lecture PDF")
    parser.add_argument("--quiz", required=True, type=Path, help="Quiz deck JSON")
    args = parser.parse_args()

    try:
        report = evaluate_quiz(_read_quiz(args.quiz), _read_slides(args.pdf))
    except ValueError as error:
        parser.error(str(error))

    print(json.dumps(report, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
