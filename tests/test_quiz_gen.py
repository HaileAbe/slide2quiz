import json
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import httpx
from google.genai.errors import APIError

from quiz_gen import (
    FALLBACK_MODEL,
    PRIMARY_MODEL,
    TERTIARY_MODEL,
    ModelsTemporarilyUnavailableError,
    generate_quiz_question,
    generate_quiz_deck,
)


def make_deck(levels: list[str]) -> dict:
    return {
        "questions": [
            {
                "question": f"Question {index}?",
                "options": ["Option A", "Option B", "Option C", "Option D"],
                "correct_answer": "Option A",
                "explanation": "Supported by the lecture slides.",
                "slide_number": 1,
                "source_file": "",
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
            "source_file": "",
            "difficulty": "Hard",
        },
    }


class GenerateQuizDeckTests(unittest.TestCase):
    def test_returns_requested_balanced_deck(self) -> None:
        deck_data = make_deck(
            ["Easy"] * 4 + ["Medium"] * 3 + ["Hard"] * 3
        )
        diagnostics = []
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
                diagnostics=diagnostics,
            )

        self.assertEqual(len(result["questions"]), 10)
        self.assertEqual(result["questions"][0]["difficulty"], "Easy")
        self.assertEqual(result["boss_battle"]["difficulty"], "Hard")
        self.assertEqual(result["generation_model"], PRIMARY_MODEL)
        self.assertEqual(len(diagnostics), 1)
        self.assertEqual(diagnostics[0]["model"], PRIMARY_MODEL)
        self.assertEqual(diagnostics[0]["status"], "succeeded")
        self.assertIn("Slide 1 text", diagnostics[0]["request_prompt"])
        self.assertIn("Question 1?", diagnostics[0]["response_text"])

    def test_correct_answer_positions_are_balanced_across_deck(self) -> None:
        deck_data = make_deck(
            ["Easy"] * 3 + ["Medium"] * 3 + ["Hard"] * 2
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
                8,
            )

        questions = [*result["questions"], result["boss_battle"]]
        positions = [
            question["options"].index(question["correct_answer"])
            for question in questions
        ]
        counts = [positions.count(position) for position in range(4)]

        self.assertLessEqual(max(counts) - min(counts), 1)
        self.assertTrue(all(
            positions[index] != positions[index - 1]
            for index in range(1, len(positions))
        ))
        for question in questions:
            self.assertEqual(
                set(question["options"]),
                {"Option A", "Option B", "Option C", "Option D"},
            )
            self.assertIn(question["correct_answer"], question["options"])

    def test_single_question_shuffles_choices_without_losing_answer(self) -> None:
        question_data = make_deck(["Easy"])["questions"][0]
        fake_client = SimpleNamespace(
            models=SimpleNamespace(
                generate_content=lambda **_kwargs: SimpleNamespace(
                    text=json.dumps(question_data)
                )
            )
        )

        with patch("quiz_gen.genai.Client", return_value=fake_client):
            result = generate_quiz_question(
                "test-key",
                "--- Slide 1 ---\nSlide 1 text",
            )

        self.assertEqual(
            set(result["options"]),
            {"Option A", "Option B", "Option C", "Option D"},
        )
        self.assertIn(result["correct_answer"], result["options"])

    def test_streaming_diagnostics_capture_latency_and_token_metrics(self) -> None:
        deck_data = make_deck(
            ["Easy"] * 2 + ["Medium"] * 2 + ["Hard"]
        )
        response_text = json.dumps(deck_data)
        midpoint = len(response_text) // 2
        usage = SimpleNamespace(
            prompt_token_count=120,
            candidates_token_count=8,
            total_token_count=128,
            cached_content_token_count=32,
        )
        calls = []

        def generate_content_stream(**kwargs):
            calls.append(kwargs)
            yield SimpleNamespace(
                text=response_text[:midpoint],
                usage_metadata=None,
            )
            yield SimpleNamespace(
                text=response_text[midpoint:],
                usage_metadata=usage,
            )

        diagnostics = []
        fake_client = SimpleNamespace(
            models=SimpleNamespace(
                generate_content_stream=generate_content_stream,
            )
        )

        with (
            patch("quiz_gen.genai.Client", return_value=fake_client),
            patch("quiz_gen.perf_counter", side_effect=[10.0, 10.2, 11.2]),
        ):
            result = generate_quiz_deck(
                "test-key",
                "--- Slide 1 ---\nSlide 1 text",
                5,
                diagnostics=diagnostics,
            )

        self.assertEqual(len(result["questions"]), 5)
        self.assertEqual(len(calls), 1)
        self.assertTrue(diagnostics[0]["streaming"])
        self.assertEqual(diagnostics[0]["duration_seconds"], 1.2)
        self.assertEqual(diagnostics[0]["ttft_seconds"], 0.2)
        self.assertEqual(diagnostics[0]["generation_seconds"], 1.0)
        self.assertEqual(diagnostics[0]["output_tokens_per_second"], 8.0)
        self.assertEqual(diagnostics[0]["usage"]["cached_content_tokens"], 32)

    def test_streaming_transient_error_uses_fallback_model(self) -> None:
        deck_data = make_deck(
            ["Easy"] * 2 + ["Medium"] * 2 + ["Hard"]
        )
        models_used = []

        def generate_content_stream(**kwargs):
            models_used.append(kwargs["model"])
            if kwargs["model"] == PRIMARY_MODEL:
                raise APIError(503, {"message": "Service unavailable"})
            yield SimpleNamespace(
                text=json.dumps(deck_data),
                usage_metadata=None,
            )

        diagnostics = []
        fake_client = SimpleNamespace(
            models=SimpleNamespace(
                generate_content_stream=generate_content_stream,
            )
        )

        with (
            patch("quiz_gen.genai.Client", return_value=fake_client),
            patch(
                "quiz_gen.perf_counter",
                side_effect=[10.0, 10.1, 11.0, 11.2, 12.0],
            ),
        ):
            result = generate_quiz_deck(
                "test-key",
                "--- Slide 1 ---\nSlide 1 text",
                5,
                diagnostics=diagnostics,
            )

        self.assertEqual(models_used, [PRIMARY_MODEL, FALLBACK_MODEL])
        self.assertEqual(result["generation_model"], FALLBACK_MODEL)
        self.assertEqual([event["status"] for event in diagnostics], [
            "failed",
            "succeeded",
        ])
        self.assertTrue(all(event["streaming"] for event in diagnostics))
        self.assertEqual(diagnostics[0]["status_code"], 503)
        self.assertEqual(diagnostics[1]["ttft_seconds"], 0.2)

    def test_normalizes_correct_answer_case_and_whitespace(self) -> None:
        deck_data = make_deck(["Easy"] * 2 + ["Medium"] * 2 + ["Hard"])
        deck_data["questions"][0]["correct_answer"] = "  option   a "
        calls = []

        def generate_content(**kwargs):
            calls.append(kwargs)
            return SimpleNamespace(text=json.dumps(deck_data))

        fake_client = SimpleNamespace(
            models=SimpleNamespace(generate_content=generate_content)
        )

        with patch("quiz_gen.genai.Client", return_value=fake_client):
            result = generate_quiz_deck(
                "test-key",
                "--- Slide 1 ---\nSlide 1 text",
                5,
            )

        self.assertEqual(len(calls), 1)
        self.assertEqual(result["questions"][0]["correct_answer"], "Option A")

    def test_retries_once_when_correct_answer_is_not_an_option(self) -> None:
        levels = ["Easy"] * 7 + ["Medium"] * 7 + ["Hard"] * 6
        invalid_deck = make_deck(levels)
        invalid_deck["questions"][18]["correct_answer"] = "Not an option"
        corrected_deck = make_deck(levels)
        responses = [invalid_deck, corrected_deck]
        calls = []

        def generate_content(**kwargs):
            calls.append(kwargs)
            return SimpleNamespace(text=json.dumps(responses.pop(0)))

        fake_client = SimpleNamespace(
            models=SimpleNamespace(generate_content=generate_content)
        )

        with patch("quiz_gen.genai.Client", return_value=fake_client):
            result = generate_quiz_deck(
                "test-key",
                "--- Slide 1 ---\nSlide 1 text",
                20,
            )

        self.assertEqual(len(calls), 2)
        self.assertIn("Question 19", calls[1]["contents"])
        self.assertEqual(
            result["questions"][18]["correct_answer"],
            "Option A",
        )

    def test_rejects_answer_mismatch_after_one_correction_attempt(self) -> None:
        levels = ["Easy"] * 2 + ["Medium"] * 2 + ["Hard"]
        invalid_deck = make_deck(levels)
        invalid_deck["questions"][0]["correct_answer"] = "Not an option"
        calls = []

        def generate_content(**kwargs):
            calls.append(kwargs)
            return SimpleNamespace(text=json.dumps(invalid_deck))

        fake_client = SimpleNamespace(
            models=SimpleNamespace(generate_content=generate_content)
        )

        with patch("quiz_gen.genai.Client", return_value=fake_client):
            with self.assertRaisesRegex(
                ValueError,
                "Question 1 correct answer is not one of its options",
            ):
                generate_quiz_deck(
                    "test-key",
                    "--- Slide 1 ---\nSlide 1 text",
                    5,
                )

        self.assertEqual(len(calls), 2)

    def test_revalidates_corrected_deck_for_course_logistics(self) -> None:
        levels = ["Easy"] * 2 + ["Medium"] * 2 + ["Hard"]
        invalid_deck = make_deck(levels)
        invalid_deck["questions"][0]["correct_answer"] = "Not an option"
        corrected_deck = make_deck(levels)
        corrected_deck["questions"][0]["question"] = (
            "Which semester project deliverables are required for submission?"
        )
        responses = [invalid_deck, corrected_deck]
        fake_client = SimpleNamespace(
            models=SimpleNamespace(
                generate_content=lambda **_kwargs: SimpleNamespace(
                    text=json.dumps(responses.pop(0))
                )
            )
        )

        with patch("quiz_gen.genai.Client", return_value=fake_client):
            with self.assertRaisesRegex(ValueError, "focused on course logistics"):
                generate_quiz_deck(
                    "test-key",
                    "--- Slide 1 ---\nSlide 1 text",
                    5,
                )

    def test_replaces_flagged_logistics_question_without_reducing_quiz_count(self) -> None:
        levels = ["Easy"] * 2 + ["Medium"] * 2 + ["Hard"]
        flagged_deck = make_deck(levels)
        flagged_deck["questions"][0]["question"] = (
            "Which semester project deliverables are required for submission?"
        )
        corrected_deck = make_deck(levels)
        corrected_deck["questions"][0]["question"] = (
            "How does the core concept affect the system's behavior?"
        )
        responses = [flagged_deck, corrected_deck]
        calls = []

        def generate_content(**kwargs):
            calls.append(kwargs)
            return SimpleNamespace(text=json.dumps(responses.pop(0)))

        fake_client = SimpleNamespace(
            models=SimpleNamespace(generate_content=generate_content)
        )

        with patch("quiz_gen.genai.Client", return_value=fake_client):
            result = generate_quiz_deck(
                "test-key",
                "--- Slide 1 ---\nSlide 1 text",
                5,
                scenario_mode=True,
            )

        self.assertEqual(len(result["questions"]), 5)
        self.assertEqual(len(calls), 2)
        self.assertIn("Question 1", calls[1]["contents"])
        self.assertIn("Scenario Lab requirements", calls[1]["contents"])
        self.assertEqual(
            result["questions"][0]["question"],
            "How does the core concept affect the system's behavior?",
        )

    def test_uses_fallback_model_after_transient_primary_error(self) -> None:
        deck_data = make_deck(["Easy"] * 2 + ["Medium"] * 2 + ["Hard"])
        models_used = []
        diagnostics = []

        def generate_content(**kwargs):
            models_used.append(kwargs["model"])
            if kwargs["model"] == PRIMARY_MODEL:
                raise APIError(503, {"message": "Service unavailable"})
            return SimpleNamespace(text=json.dumps(deck_data))

        fake_client = SimpleNamespace(
            models=SimpleNamespace(generate_content=generate_content)
        )

        with patch("quiz_gen.genai.Client", return_value=fake_client):
            result = generate_quiz_deck(
                "test-key",
                "--- Slide 1 ---\nSlide 1 text",
                5,
                diagnostics=diagnostics,
            )

        self.assertEqual(models_used, [PRIMARY_MODEL, FALLBACK_MODEL])
        self.assertEqual(result["generation_model"], FALLBACK_MODEL)
        self.assertEqual(
            [event["status"] for event in diagnostics],
            ["failed", "succeeded"],
        )
        self.assertEqual(
            [event["model"] for event in diagnostics],
            [PRIMARY_MODEL, FALLBACK_MODEL],
        )
        self.assertEqual(diagnostics[0]["status_code"], 503)

    def test_uses_fallback_model_after_primary_timeout(self) -> None:
        deck_data = make_deck(["Easy"] * 2 + ["Medium"] * 2 + ["Hard"])
        models_used = []

        def generate_content(**kwargs):
            models_used.append(kwargs["model"])
            if kwargs["model"] == PRIMARY_MODEL:
                raise httpx.ReadTimeout("Request timed out")
            return SimpleNamespace(text=json.dumps(deck_data))

        fake_client = SimpleNamespace(
            models=SimpleNamespace(generate_content=generate_content)
        )

        with patch("quiz_gen.genai.Client", return_value=fake_client) as client_factory:
            result = generate_quiz_deck(
                "test-key",
                "--- Slide 1 ---\nSlide 1 text",
                5,
            )

        client_options = client_factory.call_args.kwargs["http_options"]
        self.assertEqual(client_options.timeout, 60_000)
        self.assertEqual(client_options.client_args["timeout"], 60)
        self.assertEqual(client_options.async_client_args["timeout"], 60)
        self.assertEqual(client_options.retry_options.attempts, 1)
        self.assertEqual(models_used, [PRIMARY_MODEL, FALLBACK_MODEL])
        self.assertEqual(result["generation_model"], FALLBACK_MODEL)

    def test_uses_helium_after_primary_and_fallback_transient_errors(self) -> None:
        deck_data = make_deck(["Easy"] * 2 + ["Medium"] * 2 + ["Hard"])
        models_used = []
        diagnostics = []

        def generate_content(**kwargs):
            model = kwargs["model"]
            models_used.append(model)
            if model != TERTIARY_MODEL:
                raise APIError(503, {"message": "Service unavailable"})
            return SimpleNamespace(text=json.dumps(deck_data))

        fake_client = SimpleNamespace(
            models=SimpleNamespace(generate_content=generate_content)
        )

        with patch("quiz_gen.genai.Client", return_value=fake_client):
            result = generate_quiz_deck(
                "test-key",
                "--- Slide 1 ---\nSlide 1 text",
                5,
                diagnostics=diagnostics,
            )

        self.assertEqual(
            models_used,
            [PRIMARY_MODEL, FALLBACK_MODEL, TERTIARY_MODEL],
        )
        self.assertEqual(result["generation_model"], TERTIARY_MODEL)
        self.assertEqual(
            [event["model"] for event in diagnostics],
            [PRIMARY_MODEL, FALLBACK_MODEL, TERTIARY_MODEL],
        )
        self.assertEqual(
            [event["status"] for event in diagnostics],
            ["failed", "failed", "succeeded"],
        )

    def test_does_not_fallback_after_non_transient_primary_error(self) -> None:
        models_used = []

        def generate_content(**kwargs):
            models_used.append(kwargs["model"])
            raise APIError(400, {"message": "Invalid request"})

        fake_client = SimpleNamespace(
            models=SimpleNamespace(generate_content=generate_content)
        )

        with patch("quiz_gen.genai.Client", return_value=fake_client):
            with self.assertRaises(APIError):
                generate_quiz_deck(
                    "test-key",
                    "--- Slide 1 ---\nSlide 1 text",
                    5,
                )

        self.assertEqual(models_used, [PRIMARY_MODEL])

    def test_reports_friendly_error_when_all_models_are_busy(self) -> None:
        models_used = []

        def generate_content(**kwargs):
            models_used.append(kwargs["model"])
            raise APIError(503, {"message": "Service unavailable"})

        fake_client = SimpleNamespace(
            models=SimpleNamespace(generate_content=generate_content)
        )

        with patch("quiz_gen.genai.Client", return_value=fake_client):
            with self.assertRaisesRegex(
                ModelsTemporarilyUnavailableError,
                "wait a minute and try again",
            ):
                generate_quiz_deck(
                    "test-key",
                    "--- Slide 1 ---\nSlide 1 text",
                    5,
                )

        self.assertEqual(
            models_used,
            [PRIMARY_MODEL, FALLBACK_MODEL, TERTIARY_MODEL],
        )

    def test_rejects_quiz_that_contains_course_logistics_after_retry(self) -> None:
        rejected_deck = make_deck(["Easy"] * 2 + ["Medium"] * 2 + ["Hard"])
        rejected_deck["questions"][0]["question"] = (
            "Which semester project deliverables are required for submission?"
        )
        calls = []

        def generate_content(**kwargs):
            calls.append(kwargs)
            return SimpleNamespace(text=json.dumps(rejected_deck))

        fake_client = SimpleNamespace(
            models=SimpleNamespace(generate_content=generate_content)
        )

        with patch("quiz_gen.genai.Client", return_value=fake_client):
            with self.assertRaisesRegex(ValueError, "focused on course logistics"):
                generate_quiz_deck(
                    "test-key",
                    "--- Slide 1 ---\nConcept content",
                    5,
                )

        self.assertEqual(len(calls), 2)

    def test_rejects_course_grade_weight_question_from_user_report(self) -> None:
        rejected_deck = make_deck(["Easy"] * 2 + ["Medium"] * 2 + ["Hard"])
        rejected_deck["questions"][0]["question"] = (
            "You are reviewing course assessment requirements for your machine "
            "learning class. Which component carries the highest weighting "
            "toward your final course grade?"
        )
        rejected_deck["questions"][0]["options"] = [
            "Class participation",
            "Homework assignments",
            "Exam 1",
            "Final Project",
        ]
        rejected_deck["questions"][0]["correct_answer"] = "Final Project"
        fake_client = SimpleNamespace(
            models=SimpleNamespace(
                generate_content=lambda **_kwargs: SimpleNamespace(
                    text=json.dumps(rejected_deck)
                )
            )
        )

        with patch("quiz_gen.genai.Client", return_value=fake_client):
            with self.assertRaisesRegex(ValueError, "focused on course logistics"):
                generate_quiz_deck(
                    "test-key",
                    "--- Slide 1 ---\nConcept content",
                    5,
                )

    def test_rejects_logistics_terms_that_appear_only_in_options(self) -> None:
        rejected_deck = make_deck(["Easy"] * 2 + ["Medium"] * 2 + ["Hard"])
        rejected_deck["questions"][0]["question"] = (
            "Which item appears in the source material?"
        )
        rejected_deck["questions"][0]["options"][0] = "Homework assignments"
        fake_client = SimpleNamespace(
            models=SimpleNamespace(
                generate_content=lambda **_kwargs: SimpleNamespace(
                    text=json.dumps(rejected_deck)
                )
            )
        )

        with patch("quiz_gen.genai.Client", return_value=fake_client):
            with self.assertRaisesRegex(ValueError, "focused on course logistics"):
                generate_quiz_deck(
                    "test-key",
                    "--- Slide 1 ---\nConcept content",
                    5,
                )

    def test_returns_actionable_message_when_source_cannot_support_count(self) -> None:
        deck_data = make_deck(["Easy"])
        fake_client = SimpleNamespace(
            models=SimpleNamespace(
                generate_content=lambda **_kwargs: SimpleNamespace(
                    text=json.dumps(deck_data)
                )
            )
        )

        with patch("quiz_gen.genai.Client", return_value=fake_client):
            with self.assertRaisesRegex(
                ValueError,
                "couldn't create 5 useful questions from the selected material",
            ):
                generate_quiz_deck(
                    "test-key",
                    "--- Slide 1 ---\nConcept content",
                    5,
                )

    def test_allows_course_logistics_when_explicitly_requested(self) -> None:
        deck_data = make_deck(["Easy"] * 2 + ["Medium"] * 2 + ["Hard"])
        deck_data["questions"][0]["question"] = (
            "Which semester project deliverables are required for submission?"
        )
        response = SimpleNamespace(text=json.dumps(deck_data))
        fake_client = SimpleNamespace(
            models=SimpleNamespace(
                generate_content=lambda **_kwargs: response
            )
        )

        with patch("quiz_gen.genai.Client", return_value=fake_client):
            result = generate_quiz_deck(
                "test-key",
                "--- Slide 1 ---\nCourse content",
                5,
                topic="semester project deliverables",
            )

        self.assertEqual(len(result["questions"]), 5)

    def test_rejects_question_count_outside_supported_range(self) -> None:
        with patch("quiz_gen.genai.Client") as client:
            with self.assertRaisesRegex(ValueError, "between 5 and 30"):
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
        self.assertIn(
            "application, interpretation, comparison, diagnosis, or reasoning",
            prompt,
        )
        self.assertIn("At least half of the regular questions", prompt)
        self.assertIn("diagnoses a failure", prompt)
        self.assertIn(
            "Change the surface context while preserving the underlying mechanism",
            prompt,
        )
        self.assertIn("Do not copy distinctive slide examples", prompt)
        self.assertIn(
            "Build distractors from related concepts and likely misconceptions",
            prompt,
        )
        self.assertIn("keyword echoing, giveaway absolutes", prompt)
        self.assertIn(
            "why the closest competing idea does not",
            prompt,
        )
        self.assertIn("course administration or logistics", prompt)
        self.assertIn("plausible", prompt)
        self.assertIn("Decision-Maker Boss Battle", prompt)
        self.assertIn("realistic role with a concrete goal and constraint", prompt)
        self.assertIn("apply and connect at least two important concepts", prompt)
        self.assertIn("clearly hypothetical scenario", prompt)
        self.assertIn("four actions plausible", prompt)

    def test_scenario_mode_requires_realistic_application_scenarios(self) -> None:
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
                scenario_mode=True,
            )

        prompt = captured_prompt["contents"]
        self.assertIn(
            "Scenario Lab requirements for every regular question and the Boss Battle",
            prompt,
        )
        self.assertIn("at least two relevant interacting details", prompt)
        self.assertIn("at least two constraints compete", prompt)
        self.assertIn("do not invent a priority rule", prompt)
        self.assertIn("connect at least two source concepts", prompt)
        self.assertIn("Rotate among suitable scenario archetypes", prompt)
        self.assertIn("incident/debugging triage", prompt)
        self.assertIn("review of a flawed but plausible proposal", prompt)
        self.assertIn("usually 2-4 sentences", prompt)
        self.assertIn("do not require outside domain knowledge", prompt)
        self.assertIn("each distractor satisfy one stated constraint", prompt)
        self.assertIn("Avoid absurd options, irrelevant red herrings", prompt)
        self.assertIn("why the closest competing action would fail", prompt)
        self.assertIn("every distractor has a concrete reason to fail", prompt)

    def test_generates_and_validates_section_citations(self) -> None:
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
                "--- Section 1 ---\nDocument section text",
                5,
                source_label="Section",
            )

        self.assertEqual(len(result["questions"]), 5)

    def test_validates_file_name_with_source_unit_citation(self) -> None:
        deck_data = make_deck(["Easy"] * 2 + ["Medium"] * 2 + ["Hard"])
        for question in deck_data["questions"]:
            question["source_file"] = "lecture-a.pdf"
        deck_data["boss_battle"]["source_file"] = "lecture-b.docx"
        context = (
            "--- Slide 1 | source_file: lecture-a.pdf ---\nSlide content\n\n"
            "--- Section 1 | source_file: lecture-b.docx ---\nSection content"
        )
        fake_client = SimpleNamespace(
            models=SimpleNamespace(
                generate_content=lambda **_kwargs: SimpleNamespace(
                    text=json.dumps(deck_data)
                )
            )
        )

        with patch("quiz_gen.genai.Client", return_value=fake_client):
            result = generate_quiz_deck("test-key", context, 5)

        self.assertEqual(result["questions"][0]["source_file"], "lecture-a.pdf")
        self.assertEqual(result["boss_battle"]["source_file"], "lecture-b.docx")

    def test_rejects_source_file_not_matching_cited_unit(self) -> None:
        deck_data = make_deck(["Easy"] * 2 + ["Medium"] * 2 + ["Hard"])
        deck_data["questions"][0]["source_file"] = "other.pdf"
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
                    "--- Slide 1 | source_file: lecture.pdf ---\nSlide text",
                    5,
                )

    def test_rejects_empty_context(self) -> None:
        with patch("quiz_gen.genai.Client") as client:
            with self.assertRaisesRegex(ValueError, "No source text"):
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
