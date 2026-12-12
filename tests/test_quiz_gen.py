import json
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from quiz_gen import generate_quiz_deck


def make_deck(levels: list[str]) -> dict:
    return {
        "questions": [
            {
                "question": f"Question {index}?",
                "options": ["Option A", "Option B", "Option C", "Option D"],
                "correct_answer": "Option A",
                "explanation": "Supported by the lecture slides.",
                "slide_number": 1,
                "difficulty": level,
            }
            for index, level in enumerate(levels, start=1)
        ]
    }


class GenerateQuizDeckTests(unittest.TestCase):
    def test_returns_requested_balanced_deck(self) -> None:
        deck_data = make_deck(
            ["Easy"] * 4 + ["Medium"] * 3 + ["Hard"] * 3
        )
        fake_client = SimpleNamespace(
            models=SimpleNamespace(
                generate_content=lambda **_kwargs: SimpleNamespace(
                    text=json.dumps(deck_data)
                )
            )
        )

        with patch("quiz_gen.genai.Client", return_value=fake_client):
            result = generate_quiz_deck(
                "test-key",
                "--- Slide 1 ---\nSlide 1 text",
                10,
            )

        self.assertEqual(len(result["questions"]), 10)
        self.assertEqual(result["questions"][0]["difficulty"], "Easy")

    def test_rejects_question_count_outside_supported_range(self) -> None:
        with patch("quiz_gen.genai.Client") as client:
            with self.assertRaisesRegex(ValueError, "between 10 and 20"):
                generate_quiz_deck("test-key", "Slide text", 5)
        client.assert_not_called()

    def test_rejects_empty_context(self) -> None:
        with patch("quiz_gen.genai.Client") as client:
            with self.assertRaisesRegex(ValueError, "No slide text"):
                generate_quiz_deck("test-key", "  ", 10)
        client.assert_not_called()

    def test_rejects_unbalanced_difficulty_distribution(self) -> None:
        deck_data = make_deck(["Easy"] * 10)
        fake_client = SimpleNamespace(
            models=SimpleNamespace(
                generate_content=lambda **_kwargs: SimpleNamespace(
                    text=json.dumps(deck_data)
                )
            )
        )

        with patch("quiz_gen.genai.Client", return_value=fake_client):
            with self.assertRaisesRegex(ValueError, "difficulty distribution"):
                generate_quiz_deck(
                    "test-key",
                    "--- Slide 1 ---\nSlide 1 text",
                    10,
                )

    def test_rejects_citation_outside_retrieved_context(self) -> None:
        deck_data = make_deck(
            ["Easy"] * 4 + ["Medium"] * 3 + ["Hard"] * 3
        )
        deck_data["questions"][0]["slide_number"] = 2
        fake_client = SimpleNamespace(
            models=SimpleNamespace(
                generate_content=lambda **_kwargs: SimpleNamespace(
                    text=json.dumps(deck_data)
                )
            )
        )

        with patch("quiz_gen.genai.Client", return_value=fake_client):
            with self.assertRaisesRegex(ValueError, "not included"):
                generate_quiz_deck(
                    "test-key",
                    "--- Slide 1 ---\nSlide 1 text",
                    10,
                )


if __name__ == "__main__":
    unittest.main()
