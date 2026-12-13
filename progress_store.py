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


def initialize_progress_store(db_path: str | Path = DATABASE_PATH) -> None:
    with _database(db_path) as connection:
        connection.executescript(
            """
            CREATE TABLE IF NOT EXISTS quiz_sessions (
                quiz_id TEXT PRIMARY KEY,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                topic TEXT NOT NULL,
                source_name TEXT NOT NULL,
                questions_json TEXT NOT NULL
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
            """
        )


def create_quiz(
    deck: dict[str, Any],
    topic: str,
    source_name: str,
    db_path: str | Path = DATABASE_PATH,
) -> str:
    questions = deck.get("questions")
    if not isinstance(questions, list) or not questions:
        raise ValueError("Cannot save a quiz without questions.")

    quiz_id = str(uuid.uuid4())
    with _database(db_path) as connection:
        connection.execute(
            """
            INSERT INTO quiz_sessions (quiz_id, topic, source_name, questions_json)
            VALUES (?, ?, ?, ?)
            """,
            (
                quiz_id,
                topic.strip() or "General",
                source_name,
                json.dumps(deck, ensure_ascii=False),
            ),
        )
    return quiz_id


def list_quizzes(db_path: str | Path = DATABASE_PATH) -> list[dict[str, Any]]:
    with _database(db_path) as connection:
        rows = connection.execute(
            """
            SELECT quiz_id, created_at, topic, source_name, questions_json
            FROM quiz_sessions
            ORDER BY created_at DESC, quiz_id DESC
            """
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
) -> dict[str, Any] | None:
    with _database(db_path) as connection:
        row = connection.execute(
            """
            SELECT quiz_id, created_at, topic, source_name, questions_json
            FROM quiz_sessions
            WHERE quiz_id = ?
            """,
            (quiz_id,),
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
) -> dict[str, Any]:
    with _database(db_path) as connection:
        connection.execute("BEGIN IMMEDIATE")
        quiz_row = connection.execute(
            "SELECT questions_json FROM quiz_sessions WHERE quiz_id = ?",
            (quiz_id,),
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
) -> dict[int, list[dict[str, Any]]]:
    with _database(db_path) as connection:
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


def record_boss_battle_answer(
    quiz_id: str,
    selected_answer: str,
    db_path: str | Path = DATABASE_PATH,
) -> dict[str, Any]:
    with _database(db_path) as connection:
        connection.execute("BEGIN IMMEDIATE")
        quiz_row = connection.execute(
            "SELECT questions_json FROM quiz_sessions WHERE quiz_id = ?",
            (quiz_id,),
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
) -> dict[str, Any] | None:
    with _database(db_path) as connection:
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


def get_progress_summary(db_path: str | Path = DATABASE_PATH) -> dict[str, Any]:
    with _database(db_path) as connection:
        quiz_rows = connection.execute(
            """
            SELECT quiz_id, created_at, topic, source_name, questions_json
            FROM quiz_sessions
            ORDER BY created_at DESC, quiz_id DESC
            """
        ).fetchall()
        attempt_rows = connection.execute(
            """
            SELECT quiz_id, question_index, attempt_number, is_correct
            FROM question_attempts
            ORDER BY quiz_id, question_index, attempt_number
            """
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
