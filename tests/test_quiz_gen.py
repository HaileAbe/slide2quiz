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
        ],
        "boss_battle": {
            "question": "How do these concepts work together?",
            "options": ["Option A", "Option B", "Option C", "Option D"],
            "correct_answer": "Option A",
            "explanation": "The slide supports this combined application.",
            "slide_number": 1,
            "difficulty": "Hard",
        },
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
        self.assertEqual(result["boss_battle"]["difficulty"], "Hard")

    def test_rejects_question_count_outside_supported_range(self) -> None:
        with patch("quiz_gen.genai.Client") as client:
            with self.assertRaisesRegex(ValueError, "between 5 and 20"):
                generate_quiz_deck("test-key", "Slide text", 4)
        client.assert_not_called()

    def test_accepts_five_questions(self) -> None:
        deck_data = make_deck(["Easy"] * 2 + ["Medium"] * 2 + ["Hard"])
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
                5,
            )

        self.assertEqual(len(result["questions"]), 5)

    def test_generation_prompt_prioritizes_conceptual_questions(self) -> None:
        deck_data = make_deck(["Easy"] * 2 + ["Medium"] * 2 + ["Hard"])
        captured_prompt = {}

        def generate_content(**kwargs):
            captured_prompt["contents"] = kwargs["contents"]
            return SimpleNamespace(text=json.dumps(deck_data))

        fake_client = SimpleNamespace(
            models=SimpleNamespace(generate_content=generate_content)
        )

        with patch("quiz_gen.genai.Client", return_value=fake_client):
            generate_quiz_deck(
                "test-key",
                "--- Slide 1 ---\nConcept content",
                5,
                topic="machine learning",
            )

        prompt = captured_prompt["contents"]
        self.assertIn("machine learning", prompt)
        self.assertIn("application, interpretation, comparison, and reasoning", prompt)
        self.assertIn("course administration or logistics", prompt)
        self.assertIn("plausible", prompt)
        self.assertIn("separate Boss Battle bonus question", prompt)
        self.assertIn("at least two important concepts", prompt)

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

    def test_rejects_boss_battle_citation_outside_retrieved_context(self) -> None:
        deck_data = make_deck(["Easy"] * 2 + ["Medium"] * 2 + ["Hard"])
        deck_data["boss_battle"]["slide_number"] = 2
        fake_client = SimpleNamespace(
            models=SimpleNamespace(
                generate_content=lambda **_kwargs: SimpleNamespace(
                    text=json.dumps(deck_data)
                )
            )
        )

        with patch("quiz_gen.genai.Client", return_value=fake_client):
            with self.assertRaisesRegex(ValueError, "Boss Battle cites slide 2"):
                generate_quiz_deck(
                    "test-key",
                    "--- Slide 1 ---\nSlide 1 text",
                    5,
                )

    def test_rejects_boss_battle_that_is_not_hard(self) -> None:
        deck_data = make_deck(["Easy"] * 2 + ["Medium"] * 2 + ["Hard"])
        deck_data["boss_battle"]["difficulty"] = "Medium"
        fake_client = SimpleNamespace(
            models=SimpleNamespace(
                generate_content=lambda **_kwargs: SimpleNamespace(
                    text=json.dumps(deck_data)
                )
            )
        )

        with patch("quiz_gen.genai.Client", return_value=fake_client):
            with self.assertRaisesRegex(ValueError, "Boss Battle must have Hard"):
                generate_quiz_deck(
                    "test-key",
                    "--- Slide 1 ---\nSlide 1 text",
                    5,
                )


if __name__ == "__main__":
    unittest.main()
