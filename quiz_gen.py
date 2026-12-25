import json
import random
import re
from collections import Counter
from dataclasses import dataclass
from time import perf_counter
from typing import Literal

import httpx
from pydantic import BaseModel, Field
from google import genai
from google.genai import errors
from google.genai import types

PRIMARY_MODEL = "gemini-3.5-flash-lite"
FALLBACK_MODEL = "gemini-3.6-flash"
TERTIARY_MODEL = "gemini-helium"
GENERATION_TIMEOUT_MS = 60_000
TRANSIENT_API_ERROR_CODES = {408, 429, 500, 502, 503, 504}


class ModelsTemporarilyUnavailableError(RuntimeError):
    """Raised when all quiz models fail with transient service errors."""


@dataclass(frozen=True)
class _GenerationResponse:
    text: str
    usage_metadata: object | None


def _create_genai_client(api_key: str) -> genai.Client:
    return genai.Client(
        api_key=api_key,
        http_options=types.HttpOptions(
            timeout=GENERATION_TIMEOUT_MS,
            client_args={"timeout": GENERATION_TIMEOUT_MS / 1000},
            async_client_args={"timeout": GENERATION_TIMEOUT_MS / 1000},
            retry_options=types.HttpRetryOptions(attempts=1),
        ),
    )


def _is_transient_generation_error(
    error: errors.APIError | httpx.TimeoutException,
) -> bool:
    return isinstance(error, httpx.TimeoutException) or (
        isinstance(error, errors.APIError)
        and error.code in TRANSIENT_API_ERROR_CODES
    )


COURSE_LOGISTICS_PATTERN = re.compile(
    r"\b("
    r"semester project|project milestone|final milestone|"
    r"homework assignments?|weekly homework|weekly assignments?|"
    r"credit requirement|project proposal|progress test|"
    r"submission portal|submission format|submission requirement|"
    r"deliverables? (?:is|are|required|for submission)|"
    r"presented and defended|team submitter|course policy|"
    r"grading threshold|attendance requirement|"
    r"course assessment requirements?|"
    r"(?:highest|lowest|most|least) weighting? (?:toward|for) "
    r"(?:your )?(?:final )?course grade|"
    r"weighting? toward (?:your )?(?:final )?course grade|"
    r"final course grade|class participation|final project"
    r")\b",
    re.IGNORECASE,
)
COURSE_LOGISTICS_TOPIC_PATTERN = re.compile(
    r"\b("
    r"course administration|course logistics|homework|assignment|"
    r"deadline|grading|milestone|deliverables?|submission|syllabus|"
    r"course policy|attendance|credit requirement|progress test"
    r")\b",
    re.IGNORECASE,
)


class QuizQuestion(BaseModel):
    question: str = Field(description="The practice question text")
    options: list[str] = Field(
        description="List of exactly 4 multiple-choice options"
    )
    correct_answer: str = Field(description="The exact string of the correct option")
    explanation: str = Field(description="Brief explanation quoting or referencing the cited source content")
    slide_number: int = Field(description="The numbered source unit where this factual answer is found")
    source_file: str = Field(
        default="",
        description="Exact source filename from the cited source-unit heading, or empty when no filename is provided",
    )
    difficulty: Literal["Easy", "Medium", "Hard"] = Field(
        description="Question difficulty: Easy, Medium, or Hard"
    )


def _generate_content_with_fallback(
    client: genai.Client,
    contents: str,
    config: types.GenerateContentConfig,
    diagnostics: list[dict[str, object]] | None = None,
) -> tuple[_GenerationResponse, str]:
    def generate(model: str) -> _GenerationResponse:
        started_at = perf_counter()
        first_text_at = None
        text_parts = []
        usage_metadata = None
        streaming = hasattr(client.models, "generate_content_stream")
        try:
            if streaming:
                for chunk in client.models.generate_content_stream(
                    model=model,
                    contents=contents,
                    config=config,
                ):
                    chunk_text = chunk.text or ""
                    if chunk_text:
                        if first_text_at is None:
                            first_text_at = perf_counter()
                        text_parts.append(chunk_text)
                    chunk_usage = getattr(chunk, "usage_metadata", None)
                    if chunk_usage is not None:
                        usage_metadata = chunk_usage
                response = _GenerationResponse(
                    text="".join(text_parts),
                    usage_metadata=usage_metadata,
                )
            else:
                # Keep compatibility with lightweight legacy clients and test doubles.
                legacy_response = client.models.generate_content(
                    model=model,
                    contents=contents,
                    config=config,
                )
                response = _GenerationResponse(
                    text=legacy_response.text or "",
                    usage_metadata=getattr(
                        legacy_response, "usage_metadata", None
                    ),
                )
        except (errors.APIError, httpx.TimeoutException) as error:
            if diagnostics is not None:
                finished_at = perf_counter()
                diagnostics.append(
                    {
                        "model": model,
                        "request_prompt": contents,
                        "status": "failed",
                        "streaming": streaming,
                        "duration_seconds": round(finished_at - started_at, 3),
                        "ttft_seconds": (
                            round(first_text_at - started_at, 3)
                            if first_text_at is not None
                            else None
                        ),
                        "generation_seconds": (
                            round(finished_at - first_text_at, 3)
                            if first_text_at is not None
                            else None
                        ),
                        "error_type": type(error).__name__,
                        "status_code": getattr(error, "code", None),
                    }
                )
            raise

        if diagnostics is not None:
            usage = getattr(response, "usage_metadata", None)
            finished_at = perf_counter()
            ttft_seconds = (
                first_text_at - started_at
                if first_text_at is not None
                else None
            )
            generation_seconds = (
                finished_at - first_text_at
                if first_text_at is not None
                else None
            )
            output_tokens = getattr(usage, "candidates_token_count", None)
            diagnostics.append(
                {
                    "model": model,
                    "request_prompt": contents,
                    "request_config": {
                        "response_mime_type": getattr(
                            config, "response_mime_type", None
                        ),
                        "response_schema": getattr(
                            getattr(config, "response_schema", None),
                            "__name__",
                            None,
                        ),
                        "temperature": getattr(config, "temperature", None),
                    },
                    "response_text": response.text or "",
                    "status": "succeeded",
                    "streaming": streaming,
                    "duration_seconds": round(finished_at - started_at, 3),
                    "ttft_seconds": (
                        round(ttft_seconds, 3)
                        if ttft_seconds is not None
                        else None
                    ),
                    "generation_seconds": (
                        round(generation_seconds, 3)
                        if generation_seconds is not None
                        else None
                    ),
                    "output_tokens_per_second": (
                        round(output_tokens / generation_seconds, 2)
                        if output_tokens is not None
                        and generation_seconds is not None
                        and generation_seconds > 0
                        else None
                    ),
                    "usage": {
                        "input_tokens": getattr(usage, "prompt_token_count", None),
                        "output_tokens": output_tokens,
                        "total_tokens": getattr(usage, "total_token_count", None),
                        "cached_content_tokens": getattr(
                            usage, "cached_content_token_count", None
                        ),
                    },
                }
            )
        return response

    try:
        response = generate(PRIMARY_MODEL)
    except (errors.APIError, httpx.TimeoutException) as error:
        if not _is_transient_generation_error(error):
            raise
        try:
            response = generate(FALLBACK_MODEL)
        except (errors.APIError, httpx.TimeoutException) as fallback_error:
            if not _is_transient_generation_error(fallback_error):
                raise
            try:
                response = generate(TERTIARY_MODEL)
            except (errors.APIError, httpx.TimeoutException) as tertiary_error:
                if not _is_transient_generation_error(tertiary_error):
                    raise
                raise ModelsTemporarilyUnavailableError(
                    "Gemini is temporarily unavailable or taking too long, so the "
                    "quiz couldn't be generated. "
                    "Please wait a minute and try again."
                ) from tertiary_error
            return response, TERTIARY_MODEL
        return response, FALLBACK_MODEL
    return response, PRIMARY_MODEL


def generate_quiz_question(api_key: str, context: str) -> dict:
    """Generate one question from retrieved slide text using a JSON schema."""
    client = _create_genai_client(api_key)
    prompt = f"""You are an expert AI tutor. Based strictly on the following retrieved lecture slide context, generate 1 multiple-choice practice question with 4 options.

Retrieved Slide Context:
{context}
"""
    response, _model = _generate_content_with_fallback(
        client,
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


def _course_logistics_questions(
    deck: QuizDeck,
    requested_topic: str,
) -> list[str]:
    if COURSE_LOGISTICS_TOPIC_PATTERN.search(requested_topic):
        return []

    flagged = []
    for index, question in enumerate(
        [*deck.questions, deck.boss_battle],
        start=1,
    ):
        content = " ".join(
            [
                question.question,
                *question.options,
                question.correct_answer,
                question.explanation,
            ]
        )
        if COURSE_LOGISTICS_PATTERN.search(content):
            label = "Boss Battle" if index > len(deck.questions) else f"Question {index}"
            flagged.append(label)
    return flagged


def _canonicalize_correct_answers(
    deck: QuizDeck,
) -> list[tuple[str, QuizQuestion]]:
    unmatched: list[tuple[str, QuizQuestion]] = []
    for index, question in enumerate(
        [*deck.questions, deck.boss_battle],
        start=1,
    ):
        normalized_answer = " ".join(question.correct_answer.split()).casefold()
        matching_option = next(
            (
                option
                for option in question.options
                if " ".join(option.split()).casefold() == normalized_answer
            ),
            None,
        )
        if matching_option is None:
            label = (
                "Boss Battle"
                if index > len(deck.questions)
                else f"Question {index}"
            )
            unmatched.append((label, question))
        else:
            question.correct_answer = matching_option
    return unmatched


def _shuffle_question_options(question: QuizQuestion) -> None:
    random.SystemRandom().shuffle(question.options)


def _balance_correct_answer_positions(questions: list[QuizQuestion]) -> None:
    positions = [index % 4 for index in range(len(questions))]
    rng = random.SystemRandom()
    rng.shuffle(positions)
    while any(
        positions[index] == positions[index - 1]
        for index in range(1, len(positions))
    ):
        rng.shuffle(positions)

    for question, correct_position in zip(questions, positions):
        distractors = [
            option for option in question.options
            if option != question.correct_answer
        ]
        rng.shuffle(distractors)
        distractors.insert(correct_position, question.correct_answer)
        question.options = distractors


def generate_quiz_deck(
    api_key: str,
    context: str,
    num_questions: int,
    topic: str = "",
    source_label: str = "Slide",
    scenario_mode: bool = False,
    diagnostics: list[dict[str, object]] | None = None,
) -> dict:
    """Generate a balanced quiz and a separate, harder bonus challenge."""
    if not 5 <= num_questions <= 30:
        raise ValueError("Quiz decks must contain between 5 and 30 questions.")
    if not context.strip():
        raise ValueError("No source text was retrieved; cannot generate a grounded quiz.")

    levels = ("Easy", "Medium", "Hard")
    base_count, extra_count = divmod(num_questions, len(levels))
    distribution = {
        level: base_count + (index < extra_count)
        for index, level in enumerate(levels)
    }
    distribution_text = ", ".join(
        f"{level}: {count}" for level, count in distribution.items()
    )

    client = _create_genai_client(api_key)
    requested_topic = topic.strip() or "the main subject concepts in the source"
    scenario_instructions = ""
    if scenario_mode:
        scenario_instructions = f"""
Scenario Lab requirements for every regular question and the Boss Battle:
- Build a believable, concrete situation, not a definition question with a character's name added. Give the student a role and goal, plus at least two relevant interacting details such as a constraint, a failure symptom, a result, or a competing priority.
- When the source supports a genuine trade-off, make at least two constraints compete and state them clearly. The correct action must follow from the source-supported priorities; do not invent a priority rule or make two answers equally defensible.
- Make the student diagnose what is happening or decide what to do next. Require a short chain of reasoning: connect at least two source concepts when the retrieved material supports that, or trace one concept through a meaningful cause-and-effect sequence.
- Use realistic settings that change the surface context while keeping the course mechanism intact. Vary settings across questions; do not repeatedly reuse one generic scenario template or copy the lecture's distinctive example.
- Rotate among suitable scenario archetypes: incident/debugging triage, architecture or design choice under constraints, review of a flawed but plausible proposal, and a change in one condition that requires adapting a working approach. Use only archetypes that fit the source concepts; do not force an unsupported setting.
- Keep scenarios focused, usually 2-4 sentences. Every detail must matter to the decision; avoid extra narrative, artificial complexity, or hidden assumptions.
- Invent only clearly hypothetical situational details. The governing concepts, causal relationships, constraints, and uniquely best answer must be supported by the retrieved source; do not require outside domain knowledge.
- Make all four options plausible, specific, and parallel actions or diagnoses that a competent beginner might consider. For trade-off scenarios, make each distractor satisfy one stated constraint while violating another; otherwise, tie each distractor to a distinct, source-grounded misconception or failure mode. Avoid absurd options, irrelevant red herrings, and options that can be rejected by wording alone.
- Explain the decisive mechanism and constraint, including why the closest competing action would fail or be less suitable.
- Before finalizing, check that the scenario gives enough information to choose one best answer, that every distractor has a concrete reason to fail, and that solving it requires using the course concept rather than outside knowledge.
- Keep every option strictly to the choice, parameter, or action itself—do NOT append explanatory clauses ("to maximize...", "for creative...", "to balance...", "because...") that reveal its effect or repeat the stem's goal. Let the student supply the reasoning.
- Do not present a hypothetical scenario as a documented real event.
"""
    prompt = f"""You are an expert university-level exam writer. Generate a high-quality practice quiz based strictly on the retrieved source context.

Student's requested topic: {requested_topic}
Requested question count: {num_questions}
Difficulty distribution: {distribution_text}.

Quality requirements:
- Test important subject concepts, principles, methods, mechanisms, and relationships. At least half of the regular questions must require application, interpretation, comparison, diagnosis, or reasoning rather than a single fact lookup.
- Use the difficulty levels intentionally: Easy checks foundational understanding; Medium transfers a concept to a new example; Hard diagnoses a failure, evaluates a source-supported trade-off or constraint, or synthesizes at least two concepts.
- Change the surface context while preserving the underlying mechanism. Where possible, use a concise hypothetical setting different from the lecture's example, but do not rely on outside facts or assumptions to determine the answer.
- Do not copy distinctive slide examples, headings, labels, or buzzwords into a question stem as a shortcut to the answer. Keep necessary technical terms when they are part of the concept being tested.
- For reasoning questions, ask why an outcome occurs, which constraint matters, what would fix a failure, or which trade-off best fits the stated goal. Keep every necessary premise in the source context or explicitly mark invented scenario details as hypothetical.
- Do not ask about course administration or logistics, including grading thresholds, grade weighting, course assessment requirements, deadlines, homework, project deliverables, team sizes, course policies, or source-unit numbers, unless the student's requested topic explicitly asks about those details.
- Never ask questions whose answer is merely "According to {source_label.lower()} N..." or asks the student to recall where something appeared.
- Build distractors from related concepts and likely misconceptions in the retrieved material. Prefer plausible partial truths that answer a different question or violate one stated constraint over unrelated or absurd choices.
- Keep options parallel in grammar and similar in length and specificity. Avoid keyword echoing, giveaway absolutes, and wording that makes the correct option conspicuously more detailed. Do not make options differ only by superficial wording.
- Ensure exactly one defensible correct answer. The answer must match one option exactly.
- Give a concise explanation that explains why the answer fits the mechanism, goal, or constraint and why the closest competing idea does not; support it with the cited source unit.
- For each regular question and the Boss Battle, return the exact source filename shown in its source-unit heading as source_file. If a heading has no filename, return an empty source_file.
- Match source_file and slide_number to the same source-unit heading. Never combine a filename from one unit with the number from another.
- Use only evidence in the retrieved context; do not infer missing facts or invent content.
- Generate exactly {num_questions} distinct questions, using this difficulty distribution: {distribution_text}.
- If the context does not contain enough substantive subject matter to make {num_questions} good questions, return only the number that can be supported. Do not pad the quiz with trivial or administrative questions.
- Also generate one separate Decision-Maker Boss Battle bonus question. Put the student in a realistic role with a concrete goal and constraint, then ask what they should do next. Make the student apply and connect at least two important concepts supported by the same cited {source_label.lower()}. Create a clearly hypothetical scenario; do not present invented details as a real case or facts from the source. Keep all information needed to choose the best action in the scenario or retrieved context. Make all four actions plausible, with exactly one best-supported choice. Do not count it among the {num_questions} regular questions.

{scenario_instructions}
Every regular question and the Boss Battle must include exactly 4 distinct options, one correct answer, an evidence-based explanation, the cited source-unit number and source_file, and a difficulty of Easy, Medium, or Hard. Easy tests core understanding, Medium applies a concept to a new example, and Hard requires analysis or connecting concepts.
The Boss Battle must have difficulty Hard.

Retrieved Source Context:
{context}
"""
    request_config = types.GenerateContentConfig(
        response_mime_type="application/json",
        response_schema=QuizDeck,
        temperature=0.4,
    )
    response, model = _generate_content_with_fallback(
        client,
        contents=prompt,
        config=request_config,
        diagnostics=diagnostics,
    )
    if not response.text:
        raise ValueError("Gemini returned an empty quiz response.")

    deck = QuizDeck.model_validate_json(response.text)
    if len(deck.questions) != num_questions:
        raise ValueError(
            f"I couldn't create {num_questions} useful questions from the "
            "selected material. Try a more specific topic or upload more "
            "course content."
        )

    flagged_questions = _course_logistics_questions(deck, topic.strip())
    unmatched_answers = _canonicalize_correct_answers(deck)
    if flagged_questions or unmatched_answers:
        correction_instructions = []
        if flagged_questions:
            correction_instructions.append(
                "Rewrite only these items to test subject concepts, not course "
                f"logistics: {', '.join(flagged_questions)}."
            )
        if unmatched_answers:
            mismatch_details = "\n".join(
                f"- {label}: answer {question.correct_answer!r}; "
                f"options {question.options!r}"
                for label, question in unmatched_answers
            )
            correction_instructions.append(
                "Fix these answer-option mismatches by setting each "
                "correct_answer to exactly one of that item's options:\n"
                f"{mismatch_details}"
            )
        correction_details = "\n".join(correction_instructions)
        correction_prompt = f"""{prompt}

The previous response needs these corrections:
{correction_details}

Return the complete quiz in the required schema. Preserve every unflagged question and the requested count and difficulty distribution. Keep every replacement grounded in the retrieved source, with valid citations and exactly one defensible answer. Do not guess if the source does not support a correction.

Previous response:
{response.text}
"""
        response, model = _generate_content_with_fallback(
            client,
            contents=correction_prompt,
            config=request_config,
            diagnostics=diagnostics,
        )
        if not response.text:
            raise ValueError(
                "Gemini returned an empty response while correcting the quiz."
            )
        deck = QuizDeck.model_validate_json(response.text)
        if len(deck.questions) != num_questions:
            raise ValueError(
                f"I couldn't create {num_questions} useful questions from the "
                "selected material. Try a more specific topic or upload more "
                "course content."
            )
        flagged_questions = _course_logistics_questions(deck, topic.strip())
        if flagged_questions:
            raise ValueError(
                "This quiz draft focused on course logistics instead of subject "
                "concepts. Try a more specific topic or upload material focused "
                "on the concepts you want to practice."
            )
        unmatched_answers = _canonicalize_correct_answers(deck)
        if unmatched_answers:
            label, _question = unmatched_answers[0]
            if label == "Boss Battle":
                raise ValueError(
                    "The Boss Battle correct answer is not one of its options."
                )
            raise ValueError(
                f"{label} correct answer is not one of its options."
            )

    available_sources = {
        (int(number), source_file or "")
        for number, source_file in re.findall(
            r"--- (?:Slide|Section) (\d+)(?: \| source_file: (.*?))? ---",
            context,
        )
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
        if (question.slide_number, question.source_file) not in available_sources:
            raise ValueError(
                f"Question {index} cites {source_label.lower()} "
                f"{question.slide_number} from {question.source_file!r}, "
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
    if boss_battle.difficulty != "Hard":
        raise ValueError("The Boss Battle must have Hard difficulty.")
    if (boss_battle.slide_number, boss_battle.source_file) not in available_sources:
        raise ValueError(
            f"The Boss Battle cites {source_label.lower()} "
            f"{boss_battle.slide_number} from {boss_battle.source_file!r}, "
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

    _balance_correct_answer_positions(
        [*deck.questions, deck.boss_battle]
    )
    result = deck.model_dump()
    result["generation_model"] = model
    return result