import tempfile
import unittest
from pathlib import Path

from progress_store import (
    create_quiz,
    get_boss_battle_attempt,
    get_progress_summary,
    get_quiz_attempts,
    initialize_progress_store,
    list_quizzes,
    load_quiz,
    record_answer,
    record_boss_battle_answer,
)


SAMPLE_DECK = {
    "questions": [
        {
            "question": "Which option is correct?",
            "options": ["Correct", "Wrong A", "Wrong B", "Wrong C"],
            "correct_answer": "Correct",
            "explanation": "The slide states this.",
            "slide_number": 1,
            "difficulty": "Easy",
        },
        {
            "question": "Which answer is incorrect first?",
            "options": ["Right", "Wrong A", "Wrong B", "Wrong C"],
            "correct_answer": "Right",
            "explanation": "The slide states this.",
            "slide_number": 2,
            "difficulty": "Medium",
        },
    ],
    "boss_battle": {
        "question": "How do the concepts combine?",
        "options": ["Correct", "Wrong A", "Wrong B", "Wrong C"],
        "correct_answer": "Correct",
        "explanation": "The slide supports this combined application.",
        "slide_number": 2,
        "difficulty": "Hard",
    },
}


class ProgressStoreTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp_dir.name) / "progress.sqlite3"
        initialize_progress_store(self.db_path)
        self.quiz_id = create_quiz(
            SAMPLE_DECK,
            "Agents",
            "lecture.pdf",
            self.db_path,
        )

    def tearDown(self) -> None:
        self.temp_dir.cleanup()

    def test_saves_and_reloads_quizzes_and_attempts(self) -> None:
        record_answer(self.quiz_id, 0, "Correct", db_path=self.db_path)
        record_answer(self.quiz_id, 1, "Wrong A", db_path=self.db_path)

        initialize_progress_store(self.db_path)
        self.assertEqual(load_quiz(self.quiz_id, self.db_path)["deck"], SAMPLE_DECK)
        self.assertEqual(len(list_quizzes(self.db_path)), 1)
        attempts = get_quiz_attempts(self.quiz_id, self.db_path)
        self.assertTrue(attempts[0][0]["is_correct"])
        self.assertFalse(attempts[1][0]["is_correct"])

    def test_rejects_answering_a_question_twice_without_retry(self) -> None:
        record_answer(self.quiz_id, 0, "Correct", db_path=self.db_path)

        with self.assertRaisesRegex(ValueError, "already been answered"):
            record_answer(self.quiz_id, 0, "Wrong A", db_path=self.db_path)

    def test_retry_only_accepts_missed_questions(self) -> None:
        with self.assertRaisesRegex(ValueError, "previously missed"):
            record_answer(
                self.quiz_id,
                0,
                "Correct",
                is_retry=True,
                db_path=self.db_path,
            )

        record_answer(self.quiz_id, 1, "Wrong A", db_path=self.db_path)
        retry = record_answer(
            self.quiz_id,
            1,
            "Right",
            is_retry=True,
            db_path=self.db_path,
        )
        self.assertTrue(retry["is_correct"])

    def test_progress_summary_counts_first_answers_and_retries(self) -> None:
        record_answer(self.quiz_id, 0, "Correct", db_path=self.db_path)
        record_answer(self.quiz_id, 1, "Wrong A", db_path=self.db_path)
        record_answer(
            self.quiz_id,
            1,
            "Right",
            is_retry=True,
            db_path=self.db_path,
        )

        summary = get_progress_summary(self.db_path)

        self.assertEqual(summary["quiz_count"], 1)
        self.assertEqual(summary["answered_count"], 2)
        self.assertEqual(summary["correct_count"], 1)
        self.assertEqual(summary["accuracy"], 0.5)
        self.assertEqual(summary["retry_count"], 1)
        self.assertEqual(summary["retry_correct_count"], 1)

    def test_boss_battle_answer_is_saved_separately_from_quiz_progress(self) -> None:
        result = record_boss_battle_answer(
            self.quiz_id,
            "Correct",
            db_path=self.db_path,
        )

        self.assertTrue(result["is_correct"])
        self.assertTrue(
            get_boss_battle_attempt(self.quiz_id, self.db_path)["is_correct"]
        )
        summary = get_progress_summary(self.db_path)
        self.assertEqual(summary["answered_count"], 0)
        self.assertEqual(summary["quizzes"][0]["question_count"], 2)

    def test_boss_battle_rejects_invalid_or_duplicate_answers(self) -> None:
        with self.assertRaisesRegex(ValueError, "not one of the Boss Battle options"):
            record_boss_battle_answer(
                self.quiz_id,
                "Not an option",
                db_path=self.db_path,
            )

        record_boss_battle_answer(
            self.quiz_id,
            "Correct",
            db_path=self.db_path,
        )
        with self.assertRaisesRegex(ValueError, "already been answered"):
            record_boss_battle_answer(
                self.quiz_id,
                "Wrong A",
                db_path=self.db_path,
            )


if __name__ == "__main__":
    unittest.main()
