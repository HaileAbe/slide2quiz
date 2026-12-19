import json
import sqlite3
import uuid
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator


DATABASE_PATH = Path(__file__).with_name("study_progress.sqlite3")


def _connect(db_path: str | Path = DATABASE_PATH) -> sqlite3.Connection:
    connection = sqlite3.connect(db_path)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    return connection


@contextmanager
def _database(db_path: str | Path) -> Iterator[sqlite3.Connection]:
    connection = _connect(db_path)
    try:
        with connection:
            yield connection
    finally:
        connection.close()


def _require_user_id(user_id: str) -> str:
    if not isinstance(user_id, str) or not user_id.strip():
        raise ValueError("A signed-in user ID is required.")
    return user_id


def _require_owned_quiz(
    connection: sqlite3.Connection,
    quiz_id: str,
    user_id: str,
) -> None:
    row = connection.execute(
        "SELECT 1 FROM quiz_sessions WHERE quiz_id = ? AND owner_id = ?",
        (quiz_id, _require_user_id(user_id)),
    ).fetchone()
    if row is None:
        raise ValueError("Quiz was not found in the progress database.")


def initialize_progress_store(db_path: str | Path = DATABASE_PATH) -> None:
    with _database(db_path) as connection:
        connection.executescript(
            """
            CREATE TABLE IF NOT EXISTS quiz_sessions (
                quiz_id TEXT PRIMARY KEY,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                topic TEXT NOT NULL,
                source_name TEXT NOT NULL,
                questions_json TEXT NOT NULL,
                owner_id TEXT
            );

            CREATE TABLE IF NOT EXISTS question_attempts (
                quiz_id TEXT NOT NULL REFERENCES quiz_sessions(quiz_id)
                    ON DELETE CASCADE,
                question_index INTEGER NOT NULL,
                attempt_number INTEGER NOT NULL,
                selected_answer TEXT NOT NULL,
                is_correct INTEGER NOT NULL CHECK (is_correct IN (0, 1)),
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                PRIMARY KEY (quiz_id, question_index, attempt_number)
            );

            CREATE TABLE IF NOT EXISTS boss_battle_attempts (
                quiz_id TEXT PRIMARY KEY REFERENCES quiz_sessions(quiz_id)
                    ON DELETE CASCADE,
                selected_answer TEXT NOT NULL,
                is_correct INTEGER NOT NULL CHECK (is_correct IN (0, 1)),
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );

            CREATE TABLE IF NOT EXISTS exam_drafts (
                quiz_id TEXT NOT NULL REFERENCES quiz_sessions(quiz_id)
                    ON DELETE CASCADE,
                question_index INTEGER NOT NULL,
                selected_answer TEXT NOT NULL,
                updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                PRIMARY KEY (quiz_id, question_index)
            );
            """
        )
        connection.execute("BEGIN IMMEDIATE")
        columns = {
            row["name"]
            for row in connection.execute("PRAGMA table_info(quiz_sessions)")
        }
        if "owner_id" not in columns:
            connection.execute("ALTER TABLE quiz_sessions ADD COLUMN owner_id TEXT")
        connection.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_quiz_sessions_owner_created
            ON quiz_sessions(owner_id, created_at DESC, quiz_id DESC)
            """
        )


def create_quiz(
    deck: dict[str, Any],
    topic: str,
    source_name: str,
    db_path: str | Path = DATABASE_PATH,
    *,
    user_id: str,
) -> str:
    questions = deck.get("questions")
    if not isinstance(questions, list) or not questions:
        raise ValueError("Cannot save a quiz without questions.")

    quiz_id = str(uuid.uuid4())
    with _database(db_path) as connection:
        connection.execute(
            """
            INSERT INTO quiz_sessions
                (quiz_id, topic, source_name, questions_json, owner_id)
            VALUES (?, ?, ?, ?, ?)
            """,
            (
                quiz_id,
                topic.strip() or "General",
                source_name,
                json.dumps(deck, ensure_ascii=False),
                _require_user_id(user_id),
            ),
        )
    return quiz_id


def get_exam_draft_answers(
    quiz_id: str,
    db_path: str | Path = DATABASE_PATH,
    *,
    user_id: str,
) -> dict[int, str]:
    with _database(db_path) as connection:
        _require_owned_quiz(connection, quiz_id, user_id)
        rows = connection.execute(
            """
            SELECT question_index, selected_answer
            FROM exam_drafts
            WHERE quiz_id = ?
            ORDER BY question_index
            """,
            (quiz_id,),
        ).fetchall()
    return {row["question_index"]: row["selected_answer"] for row in rows}


def save_exam_draft_answers(
    quiz_id: str,
    answers: dict[int, str],
    db_path: str | Path = DATABASE_PATH,
    *,
    user_id: str,
) -> None:
    _require_user_id(user_id)
    if not answers:
        return

    with _database(db_path) as connection:
        connection.execute("BEGIN IMMEDIATE")
        quiz_row = connection.execute(
            """
            SELECT questions_json FROM quiz_sessions
            WHERE quiz_id = ? AND owner_id = ?
            """,
            (quiz_id, _require_user_id(user_id)),
        ).fetchone()
        if quiz_row is None:
            raise ValueError("Quiz was not found in the progress database.")

        deck = json.loads(quiz_row["questions_json"])
        if deck.get("study_mode") != "exam":
            raise ValueError("Draft answers can only be saved for exam-mode quizzes.")

        questions = deck.get("questions", [])
        for question_index, selected_answer in answers.items():
            if not isinstance(question_index, int) or not 0 <= question_index < len(questions):
                raise ValueError("Question index is outside the saved quiz.")
            if not isinstance(selected_answer, str) or not any(
                isinstance(option, str)
                and option.strip().casefold() == selected_answer.strip().casefold()
                for option in questions[question_index].get("options", [])
            ):
                raise ValueError("Selected answer is not one of this question's options.")

        connection.executemany(
            """
            INSERT INTO exam_drafts (quiz_id, question_index, selected_answer)
            VALUES (?, ?, ?)
            ON CONFLICT (quiz_id, question_index) DO UPDATE SET
                selected_answer = excluded.selected_answer,
                updated_at = CURRENT_TIMESTAMP
            """,
            [
                (quiz_id, question_index, selected_answer)
                for question_index, selected_answer in answers.items()
            ],
        )


def record_exam_submission(
    quiz_id: str,
    answers: dict[int, str],
    db_path: str | Path = DATABASE_PATH,
    *,
    user_id: str,
) -> list[dict[str, Any]]:
    with _database(db_path) as connection:
        connection.execute("BEGIN IMMEDIATE")
        quiz_row = connection.execute(
            """
            SELECT questions_json FROM quiz_sessions
            WHERE quiz_id = ? AND owner_id = ?
            """,
            (quiz_id, _require_user_id(user_id)),
        ).fetchone()
        if quiz_row is None:
            raise ValueError("Quiz was not found in the progress database.")

        deck = json.loads(quiz_row["questions_json"])
        if deck.get("study_mode") != "exam":
            raise ValueError("Only exam-mode quizzes can be submitted as an exam.")
        questions = deck.get("questions", [])
        expected_indices = set(range(len(questions)))
        if set(answers) != expected_indices:
            raise ValueError("Answer every question before submitting the exam.")

        previous = connection.execute(
            """
            SELECT 1 FROM question_attempts
            WHERE quiz_id = ?
            LIMIT 1
            """,
            (quiz_id,),
        ).fetchone()
        if previous is not None:
            raise ValueError("This exam has already been submitted.")

        results = []
        rows_to_insert = []
        for question_index, question in enumerate(questions):
            selected_answer = answers[question_index]
            options = question.get("options", [])
            if not isinstance(selected_answer, str) or not any(
                isinstance(option, str)
                and option.strip().casefold() == selected_answer.strip().casefold()
                for option in options
            ):
                raise ValueError("Selected answer is not one of this question's options.")
            is_correct = (
                selected_answer.strip().casefold()
                == question["correct_answer"].strip().casefold()
            )
            rows_to_insert.append(
                (quiz_id, question_index, 1, selected_answer, int(is_correct))
            )
            results.append(
                {
                    "question_index": question_index,
                    "selected_answer": selected_answer,
                    "is_correct": is_correct,
                }
            )

        connection.executemany(
            """
            INSERT INTO question_attempts
                (quiz_id, question_index, attempt_number, selected_answer, is_correct)
            VALUES (?, ?, ?, ?, ?)
            """,
            rows_to_insert,
        )
        connection.execute("DELETE FROM exam_drafts WHERE quiz_id = ?", (quiz_id,))

    return results


def list_quizzes(
    db_path: str | Path = DATABASE_PATH,
    *,
    user_id: str,
) -> list[dict[str, Any]]:
    with _database(db_path) as connection:
        rows = connection.execute(
            """
            SELECT quiz_id, created_at, topic, source_name, questions_json
            FROM quiz_sessions
            WHERE owner_id = ?
            ORDER BY created_at DESC, quiz_id DESC
            """,
            (_require_user_id(user_id),),
        ).fetchall()

    return [
        {
            "quiz_id": row["quiz_id"],
            "created_at": row["created_at"],
            "topic": row["topic"],
            "source_name": row["source_name"],
            "question_count": len(json.loads(row["questions_json"])["questions"]),
        }
        for row in rows
    ]


def load_quiz(
    quiz_id: str,
    db_path: str | Path = DATABASE_PATH,
    *,
    user_id: str,
) -> dict[str, Any] | None:
    with _database(db_path) as connection:
        row = connection.execute(
            """
            SELECT quiz_id, created_at, topic, source_name, questions_json
            FROM quiz_sessions
            WHERE quiz_id = ? AND owner_id = ?
            """,
            (quiz_id, _require_user_id(user_id)),
        ).fetchone()

    if row is None:
        return None

    return {
        "quiz_id": row["quiz_id"],
        "created_at": row["created_at"],
        "topic": row["topic"],
        "source_name": row["source_name"],
        "deck": json.loads(row["questions_json"]),
    }


def record_answer(
    quiz_id: str,
    question_index: int,
    selected_answer: str,
    is_retry: bool = False,
    db_path: str | Path = DATABASE_PATH,
    *,
    user_id: str,
) -> dict[str, Any]:
    with _database(db_path) as connection:
        connection.execute("BEGIN IMMEDIATE")
        quiz_row = connection.execute(
            """
            SELECT questions_json FROM quiz_sessions
            WHERE quiz_id = ? AND owner_id = ?
            """,
            (quiz_id, _require_user_id(user_id)),
        ).fetchone()
        if quiz_row is None:
            raise ValueError("Quiz was not found in the progress database.")

        deck = json.loads(quiz_row["questions_json"])
        questions = deck["questions"]
        if not 0 <= question_index < len(questions):
            raise ValueError("Question index is outside the saved quiz.")

        question = questions[question_index]
        options = question.get("options", [])
        if not any(
            isinstance(option, str)
            and option.strip().casefold() == selected_answer.strip().casefold()
            for option in options
        ):
            raise ValueError("Selected answer is not one of this question's options.")

        previous = connection.execute(
            """
            SELECT attempt_number, is_correct
            FROM question_attempts
            WHERE quiz_id = ? AND question_index = ?
            ORDER BY attempt_number DESC
            LIMIT 1
            """,
            (quiz_id, question_index),
        ).fetchone()

        if is_retry:
            if previous is None or previous["is_correct"]:
                raise ValueError("Only a previously missed question can be retried.")
        elif previous is not None:
            raise ValueError("This question has already been answered.")

        attempt_number = 1 if previous is None else previous["attempt_number"] + 1
        is_correct = (
            selected_answer.strip().casefold()
            == question["correct_answer"].strip().casefold()
        )
        connection.execute(
            """
            INSERT INTO question_attempts
                (quiz_id, question_index, attempt_number, selected_answer, is_correct)
            VALUES (?, ?, ?, ?, ?)
            """,
            (quiz_id, question_index, attempt_number, selected_answer, int(is_correct)),
        )

    return {
        "attempt_number": attempt_number,
        "selected_answer": selected_answer,
        "is_correct": is_correct,
    }


def get_quiz_attempts(
    quiz_id: str,
    db_path: str | Path = DATABASE_PATH,
    *,
    user_id: str,
) -> dict[int, list[dict[str, Any]]]:
    with _database(db_path) as connection:
        _require_owned_quiz(connection, quiz_id, user_id)
        rows = connection.execute(
            """
            SELECT question_index, attempt_number, selected_answer, is_correct, created_at
            FROM question_attempts
            WHERE quiz_id = ?
            ORDER BY question_index, attempt_number
            """,
            (quiz_id,),
        ).fetchall()

    attempts: dict[int, list[dict[str, Any]]] = {}
    for row in rows:
        attempts.setdefault(row["question_index"], []).append(
            {
                "attempt_number": row["attempt_number"],
                "selected_answer": row["selected_answer"],
                "is_correct": bool(row["is_correct"]),
                "created_at": row["created_at"],
            }
        )
    return attempts


def get_misconception_entries(
    db_path: str | Path = DATABASE_PATH,
    *,
    user_id: str,
) -> list[dict[str, Any]]:
    with _database(db_path) as connection:
        question_rows = connection.execute(
            """
            SELECT
                qs.quiz_id,
                qs.created_at AS quiz_created_at,
                qs.topic,
                qs.source_name,
                qs.questions_json,
                qa.question_index,
                qa.selected_answer,
                qa.created_at AS missed_at
            FROM question_attempts qa
            JOIN quiz_sessions qs ON qs.quiz_id = qa.quiz_id
            WHERE qa.is_correct = 0 AND qs.owner_id = ?
            ORDER BY qa.created_at DESC, qs.quiz_id, qa.question_index
            """,
            (_require_user_id(user_id),),
        ).fetchall()
        boss_rows = connection.execute(
            """
            SELECT
                qs.quiz_id,
                qs.created_at AS quiz_created_at,
                qs.topic,
                qs.source_name,
                qs.questions_json,
                ba.selected_answer,
                ba.created_at AS missed_at
            FROM boss_battle_attempts ba
            JOIN quiz_sessions qs ON qs.quiz_id = ba.quiz_id
            WHERE ba.is_correct = 0 AND qs.owner_id = ?
            ORDER BY ba.created_at DESC, qs.quiz_id
            """,
            (_require_user_id(user_id),),
        ).fetchall()

    entries: dict[tuple[str, int | str], dict[str, Any]] = {}
    for row in question_rows:
        key = (row["quiz_id"], row["question_index"])
        if key not in entries:
            deck = json.loads(row["questions_json"])
            question = deck["questions"][row["question_index"]]
            entries[key] = {
                "quiz_id": row["quiz_id"],
                "topic": row["topic"],
                "source_name": row["source_name"],
                "source_label": deck.get("source_label", "Slide"),
                "source_file": question.get("source_file", ""),
                "question": question["question"],
                "correct_answer": question["correct_answer"],
                "explanation": question["explanation"],
                "source_number": question["slide_number"],
                "missed_at": row["missed_at"],
                "wrong_answers": [],
                "miss_count": 0,
            }
        entries[key]["wrong_answers"].append(row["selected_answer"])
        entries[key]["miss_count"] += 1

    for row in boss_rows:
        key = (row["quiz_id"], "boss_battle")
        if key in entries:
            continue
        deck = json.loads(row["questions_json"])
        boss_battle = deck.get("boss_battle")
        if not isinstance(boss_battle, dict):
            continue
        entries[key] = {
            "quiz_id": row["quiz_id"],
            "topic": row["topic"],
            "source_name": row["source_name"],
            "source_label": deck.get("source_label", "Slide"),
            "source_file": boss_battle.get("source_file", ""),
            "question": boss_battle["question"],
            "correct_answer": boss_battle["correct_answer"],
            "explanation": boss_battle["explanation"],
            "source_number": boss_battle["slide_number"],
            "missed_at": row["missed_at"],
            "wrong_answers": [row["selected_answer"]],
            "miss_count": 1,
        }

    return sorted(
        entries.values(),
        key=lambda entry: entry["missed_at"],
        reverse=True,
    )


def record_boss_battle_answer(
    quiz_id: str,
    selected_answer: str,
    db_path: str | Path = DATABASE_PATH,
    *,
    user_id: str,
) -> dict[str, Any]:
    with _database(db_path) as connection:
        connection.execute("BEGIN IMMEDIATE")
        quiz_row = connection.execute(
            """
            SELECT questions_json FROM quiz_sessions
            WHERE quiz_id = ? AND owner_id = ?
            """,
            (quiz_id, _require_user_id(user_id)),
        ).fetchone()
        if quiz_row is None:
            raise ValueError("Quiz was not found in the progress database.")

        deck = json.loads(quiz_row["questions_json"])
        boss_battle = deck.get("boss_battle")
        if not isinstance(boss_battle, dict):
            raise ValueError("This quiz does not have a Boss Battle challenge.")
        if not any(
            isinstance(option, str)
            and option.strip().casefold() == selected_answer.strip().casefold()
            for option in boss_battle.get("options", [])
        ):
            raise ValueError("Selected answer is not one of the Boss Battle options.")

        previous = connection.execute(
            "SELECT 1 FROM boss_battle_attempts WHERE quiz_id = ?",
            (quiz_id,),
        ).fetchone()
        if previous is not None:
            raise ValueError("The Boss Battle has already been answered.")

        is_correct = (
            selected_answer.strip().casefold()
            == boss_battle["correct_answer"].strip().casefold()
        )
        connection.execute(
            """
            INSERT INTO boss_battle_attempts (quiz_id, selected_answer, is_correct)
            VALUES (?, ?, ?)
            """,
            (quiz_id, selected_answer, int(is_correct)),
        )

    return {"selected_answer": selected_answer, "is_correct": is_correct}


def get_boss_battle_attempt(
    quiz_id: str,
    db_path: str | Path = DATABASE_PATH,
    *,
    user_id: str,
) -> dict[str, Any] | None:
    with _database(db_path) as connection:
        _require_owned_quiz(connection, quiz_id, user_id)
        row = connection.execute(
            """
            SELECT selected_answer, is_correct, created_at
            FROM boss_battle_attempts
            WHERE quiz_id = ?
            """,
            (quiz_id,),
        ).fetchone()

    if row is None:
        return None
    return {
        "selected_answer": row["selected_answer"],
        "is_correct": bool(row["is_correct"]),
        "created_at": row["created_at"],
    }


def get_progress_summary(
    db_path: str | Path = DATABASE_PATH,
    *,
    user_id: str,
) -> dict[str, Any]:
    with _database(db_path) as connection:
        quiz_rows = connection.execute(
            """
            SELECT quiz_id, created_at, topic, source_name, questions_json
            FROM quiz_sessions
            WHERE owner_id = ?
            ORDER BY created_at DESC, quiz_id DESC
            """,
            (_require_user_id(user_id),),
        ).fetchall()
        attempt_rows = connection.execute(
            """
            SELECT qa.quiz_id, qa.question_index, qa.attempt_number, qa.is_correct
            FROM question_attempts qa
            JOIN quiz_sessions qs ON qs.quiz_id = qa.quiz_id
            WHERE qs.owner_id = ?
            ORDER BY qa.quiz_id, qa.question_index, qa.attempt_number
            """,
            (_require_user_id(user_id),),
        ).fetchall()

    first_attempts: dict[tuple[str, int], bool] = {}
    retry_attempts = 0
    retry_correct = 0
    for row in attempt_rows:
        key = (row["quiz_id"], row["question_index"])
        if row["attempt_number"] == 1:
            first_attempts[key] = bool(row["is_correct"])
        else:
            retry_attempts += 1
            retry_correct += bool(row["is_correct"])

    correct_first = sum(first_attempts.values())
    total_first = len(first_attempts)
    quizzes = []
    for row in quiz_rows:
        deck = json.loads(row["questions_json"])
        quiz_results = [
            result
            for (saved_quiz_id, _), result in first_attempts.items()
            if saved_quiz_id == row["quiz_id"]
        ]
        quizzes.append(
            {
                "quiz_id": row["quiz_id"],
                "created_at": row["created_at"],
                "topic": row["topic"],
                "source_name": row["source_name"],
                "question_count": len(deck["questions"]),
                "answered_count": len(quiz_results),
                "correct_count": sum(quiz_results),
                "accuracy": (
                    sum(quiz_results) / len(quiz_results)
                    if quiz_results
                    else None
                ),
            }
        )

    return {
        "quiz_count": len(quiz_rows),
        "answered_count": total_first,
        "correct_count": correct_first,
        "accuracy": correct_first / total_first if total_first else None,
        "retry_count": retry_attempts,
        "retry_correct_count": retry_correct,
        "retry_accuracy": retry_correct / retry_attempts if retry_attempts else None,
        "quizzes": quizzes,
    }
