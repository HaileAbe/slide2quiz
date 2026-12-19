import sqlite3
import tempfile
import unittest
from pathlib import Path

from progress_store import (
    create_quiz,
    get_boss_battle_attempt,
    get_exam_draft_answers,
    get_misconception_entries,
    get_progress_summary,
    get_quiz_attempts,
    initialize_progress_store,
    list_quizzes,
    load_quiz,
    record_answer,
    record_boss_battle_answer,
    record_exam_submission,
    save_exam_draft_answers,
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
USER_ID = "test-user"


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
            user_id=USER_ID,
        )

    def tearDown(self) -> None:
        self.temp_dir.cleanup()

    def create_exam(self) -> str:
        return create_quiz(
            {**SAMPLE_DECK, "study_mode": "exam"},
            "Agents",
            "lecture.pdf",
            self.db_path,
            user_id=USER_ID,
        )

    def test_saves_and_reloads_quizzes_and_attempts(self) -> None:
        record_answer(self.quiz_id, 0, "Correct", db_path=self.db_path, user_id=USER_ID)
        record_answer(self.quiz_id, 1, "Wrong A", db_path=self.db_path, user_id=USER_ID)

        initialize_progress_store(self.db_path)
        self.assertEqual(
            load_quiz(self.quiz_id, self.db_path, user_id=USER_ID)["deck"],
            SAMPLE_DECK,
        )
        self.assertEqual(len(list_quizzes(self.db_path, user_id=USER_ID)), 1)
        attempts = get_quiz_attempts(self.quiz_id, self.db_path, user_id=USER_ID)
        self.assertTrue(attempts[0][0]["is_correct"])
        self.assertFalse(attempts[1][0]["is_correct"])

    def test_quiz_history_and_answers_are_isolated_by_user(self) -> None:
        record_answer(
            self.quiz_id,
            0,
            "Correct",
            db_path=self.db_path,
            user_id=USER_ID,
        )

        self.assertEqual(list_quizzes(self.db_path, user_id="other-user"), [])
        self.assertIsNone(
            load_quiz(self.quiz_id, self.db_path, user_id="other-user")
        )
        self.assertEqual(
            get_progress_summary(
                self.db_path,
                user_id="other-user",
            )["quiz_count"],
            0,
        )
        with self.assertRaisesRegex(ValueError, "Quiz was not found"):
            get_quiz_attempts(
                self.quiz_id,
                self.db_path,
                user_id="other-user",
            )
        with self.assertRaisesRegex(ValueError, "Quiz was not found"):
            record_answer(
                self.quiz_id,
                1,
                "Wrong A",
                db_path=self.db_path,
                user_id="other-user",
            )

    def test_migration_leaves_legacy_quizzes_unowned_and_hidden(self) -> None:
        legacy_path = Path(self.temp_dir.name) / "legacy.sqlite3"
        with sqlite3.connect(legacy_path) as connection:
            connection.execute(
                """
                CREATE TABLE quiz_sessions (
                    quiz_id TEXT PRIMARY KEY,
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    topic TEXT NOT NULL,
                    source_name TEXT NOT NULL,
                    questions_json TEXT NOT NULL
                )
                """
            )
            connection.execute(
                """
                INSERT INTO quiz_sessions
                    (quiz_id, topic, source_name, questions_json)
                VALUES (?, ?, ?, ?)
                """,
                ("legacy-quiz", "Legacy", "old.pdf", "{}"),
            )

        initialize_progress_store(legacy_path)

        self.assertEqual(list_quizzes(legacy_path, user_id=USER_ID), [])
        with sqlite3.connect(legacy_path) as connection:
            owner_id = connection.execute(
                "SELECT owner_id FROM quiz_sessions WHERE quiz_id = ?",
                ("legacy-quiz",),
            ).fetchone()[0]
        self.assertIsNone(owner_id)

    def test_rejects_answering_a_question_twice_without_retry(self) -> None:
        record_answer(self.quiz_id, 0, "Correct", db_path=self.db_path, user_id=USER_ID)

        with self.assertRaisesRegex(ValueError, "already been answered"):
            record_answer(
                self.quiz_id,
                0,
                "Wrong A",
                db_path=self.db_path,
                user_id=USER_ID,
            )

    def test_retry_only_accepts_missed_questions(self) -> None:
        with self.assertRaisesRegex(ValueError, "previously missed"):
            record_answer(
                self.quiz_id,
                0,
                "Correct",
                is_retry=True,
                db_path=self.db_path,
                user_id=USER_ID,
            )

        record_answer(self.quiz_id, 1, "Wrong A", db_path=self.db_path, user_id=USER_ID)
        retry = record_answer(
            self.quiz_id,
            1,
            "Right",
            is_retry=True,
            db_path=self.db_path,
            user_id=USER_ID,
        )
        self.assertTrue(retry["is_correct"])

    def test_progress_summary_counts_first_answers_and_retries(self) -> None:
        record_answer(self.quiz_id, 0, "Correct", db_path=self.db_path, user_id=USER_ID)
        record_answer(self.quiz_id, 1, "Wrong A", db_path=self.db_path, user_id=USER_ID)
        record_answer(
            self.quiz_id,
            1,
            "Right",
            is_retry=True,
            db_path=self.db_path,
            user_id=USER_ID,
        )

        summary = get_progress_summary(self.db_path, user_id=USER_ID)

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
            user_id=USER_ID,
        )

        self.assertTrue(result["is_correct"])
        self.assertTrue(
            get_boss_battle_attempt(
                self.quiz_id,
                self.db_path,
                user_id=USER_ID,
            )["is_correct"]
        )
        summary = get_progress_summary(self.db_path, user_id=USER_ID)
        self.assertEqual(summary["answered_count"], 0)
        self.assertEqual(summary["quizzes"][0]["question_count"], 2)

    def test_boss_battle_rejects_invalid_or_duplicate_answers(self) -> None:
        with self.assertRaisesRegex(ValueError, "not one of the Boss Battle options"):
            record_boss_battle_answer(
                self.quiz_id,
                "Not an option",
                db_path=self.db_path,
                user_id=USER_ID,
            )

        record_boss_battle_answer(
            self.quiz_id,
            "Correct",
            db_path=self.db_path,
            user_id=USER_ID,
        )
        with self.assertRaisesRegex(ValueError, "already been answered"):
            record_boss_battle_answer(
                self.quiz_id,
                "Wrong A",
                db_path=self.db_path,
                user_id=USER_ID,
            )

    def test_misconception_museum_lists_misses_and_groups_repeated_wrong_answers(self) -> None:
        record_answer(self.quiz_id, 1, "Wrong A", db_path=self.db_path, user_id=USER_ID)
        record_answer(
            self.quiz_id,
            1,
            "Wrong B",
            is_retry=True,
            db_path=self.db_path,
            user_id=USER_ID,
        )
        record_answer(
            self.quiz_id,
            1,
            "Right",
            is_retry=True,
            db_path=self.db_path,
            user_id=USER_ID,
        )
        record_boss_battle_answer(
            self.quiz_id,
            "Wrong C",
            db_path=self.db_path,
            user_id=USER_ID,
        )

        entries = get_misconception_entries(self.db_path, user_id=USER_ID)
        question_entry = next(
            entry for entry in entries if entry["question"].startswith("Which answer")
        )
        boss_entry = next(
            entry for entry in entries if entry["question"].startswith("How do")
        )

        self.assertEqual(question_entry["wrong_answers"], ["Wrong A", "Wrong B"])
        self.assertEqual(question_entry["miss_count"], 2)
        self.assertEqual(question_entry["correct_answer"], "Right")
        self.assertEqual(question_entry["source_label"], "Slide")
        self.assertEqual(boss_entry["wrong_answers"], ["Wrong C"])

    def test_exam_drafts_are_saved_and_resumable(self) -> None:
        exam_id = self.create_exam()
        save_exam_draft_answers(
            exam_id,
            {0: "Correct"},
            db_path=self.db_path,
            user_id=USER_ID,
        )
        save_exam_draft_answers(
            exam_id,
            {0: "Wrong A", 1: "Right"},
            db_path=self.db_path,
            user_id=USER_ID,
        )

        self.assertEqual(
            get_exam_draft_answers(exam_id, self.db_path, user_id=USER_ID),
            {0: "Wrong A", 1: "Right"},
        )
        self.assertEqual(
            get_quiz_attempts(exam_id, self.db_path, user_id=USER_ID),
            {},
        )

    def test_exam_submission_records_all_answers_and_clears_draft(self) -> None:
        exam_id = self.create_exam()
        answers = {0: "Correct", 1: "Wrong A"}
        save_exam_draft_answers(
            exam_id,
            answers,
            db_path=self.db_path,
            user_id=USER_ID,
        )

        results = record_exam_submission(
            exam_id,
            answers,
            db_path=self.db_path,
            user_id=USER_ID,
        )

        self.assertEqual([result["is_correct"] for result in results], [True, False])
        self.assertEqual(
            get_exam_draft_answers(exam_id, self.db_path, user_id=USER_ID),
            {},
        )
        self.assertEqual(
            len(get_quiz_attempts(exam_id, self.db_path, user_id=USER_ID)),
            2,
        )
        self.assertEqual(
            get_progress_summary(self.db_path, user_id=USER_ID)["answered_count"],
            2,
        )

        with self.assertRaisesRegex(ValueError, "already been submitted"):
            record_exam_submission(
                exam_id,
                answers,
                db_path=self.db_path,
                user_id=USER_ID,
            )

    def test_exam_submission_rejects_incomplete_or_invalid_answers_atomically(self) -> None:
        exam_id = self.create_exam()

        with self.assertRaisesRegex(ValueError, "Answer every question"):
            record_exam_submission(
                exam_id,
                {0: "Correct"},
                db_path=self.db_path,
                user_id=USER_ID,
            )
        with self.assertRaisesRegex(ValueError, "not one of this question"):
            record_exam_submission(
                exam_id,
                {0: "Correct", 1: "Not an option"},
                db_path=self.db_path,
                user_id=USER_ID,
            )

        self.assertEqual(
            get_quiz_attempts(exam_id, self.db_path, user_id=USER_ID),
            {},
        )

    def test_exam_drafts_are_only_allowed_for_exam_quizzes(self) -> None:
        with self.assertRaisesRegex(ValueError, "only be saved for exam-mode"):
            save_exam_draft_answers(
                self.quiz_id,
                {0: "Correct"},
                db_path=self.db_path,
                user_id=USER_ID,
            )


if __name__ == "__main__":
    unittest.main()
