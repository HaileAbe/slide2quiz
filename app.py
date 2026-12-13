import os
import streamlit as st
from dotenv import load_dotenv

from parser import extract_slides, extract_pptx_slides
from vector_store import get_chroma_collection, index_slides, search_slides
from quiz_gen import generate_quiz_deck
from exporter import create_study_guide_pdf
from progress_store import (
    create_quiz,
    get_boss_battle_attempt,
    get_progress_summary,
    get_quiz_attempts,
    initialize_progress_store,
    load_quiz,
    record_answer,
    record_boss_battle_answer,
)

# 1. Load environment variables
load_dotenv()
api_key = os.getenv("GEMINI_API_KEY")

# 2. Page Configuration
st.set_page_config(page_title="Exam Prep Agent", page_icon="📚")
st.title("📚 Lecture-Grounded Exam Prep Agent")
st.subheader("Turn your lecture slides into a cited practice quiz.")

# 3. Session State Initialization
if "current_deck" not in st.session_state:
    st.session_state.current_deck = None
if "current_quiz_id" not in st.session_state:
    st.session_state.current_quiz_id = None
if "quiz_mode" not in st.session_state:
    st.session_state.quiz_mode = "initial"

initialize_progress_store()

# 4. Initialize ChromaDB
@st.cache_resource
def init_chroma():
    return get_chroma_collection()

collection = init_chroma()

# 5. Persistent Study Progress
progress = get_progress_summary()
st.sidebar.markdown("### Study Progress")
st.sidebar.metric("Quizzes saved", progress["quiz_count"])
st.sidebar.metric("Questions answered", progress["answered_count"])
if progress["accuracy"] is not None:
    st.sidebar.metric("First-attempt accuracy", f"{progress['accuracy']:.0%}")
if progress["retry_count"]:
    st.sidebar.metric(
        "Retry accuracy",
        f"{progress['retry_accuracy']:.0%}",
    )
st.sidebar.caption("Progress is stored locally on this computer (single-student demo).")

if progress["quizzes"]:
    quiz_options = {
        (
            f"{quiz['created_at']} · {quiz['topic']} "
            f"({quiz['answered_count']}/{quiz['question_count']} answered) "
            f"[{quiz['quiz_id'][:8]}]"
        ): quiz["quiz_id"]
        for quiz in progress["quizzes"]
    }
    selected_quiz_label = st.sidebar.selectbox(
        "Resume a saved quiz",
        options=list(quiz_options),
    )
    if st.sidebar.button("Load selected quiz"):
        saved_quiz = load_quiz(quiz_options[selected_quiz_label])
        if saved_quiz is None:
            st.sidebar.error("That saved quiz could not be found.")
        else:
            st.session_state.current_quiz_id = saved_quiz["quiz_id"]
            st.session_state.current_deck = saved_quiz["deck"]
            st.session_state.quiz_mode = "initial"
            st.rerun()

with st.expander("Study Progress History"):
    st.caption(
        "Accuracy uses first answers only. Readiness is an estimate based on "
        "this quiz, not a prediction of exam performance."
    )
    if progress["quizzes"]:
        st.dataframe(
            [
                {
                    "Date": quiz["created_at"],
                    "Topic": quiz["topic"],
                    "Source file": quiz["source_name"],
                    "Answered": f"{quiz['answered_count']}/{quiz['question_count']}",
                    "First-try accuracy": (
                        f"{quiz['accuracy']:.0%}"
                        if quiz["accuracy"] is not None
                        else "Not started"
                    ),
                }
                for quiz in progress["quizzes"]
            ],
            hide_index=True,
            use_container_width=True,
        )
    else:
        st.info("Your completed quiz activity will appear here.")

# 5. File Uploader Widget
uploaded_file = st.file_uploader("Upload Lecture Slide Deck (PDF or PowerPoint)", type=["pdf", "pptx"])

if uploaded_file is not None:
    if "indexed_file" not in st.session_state or st.session_state.indexed_file != uploaded_file.name:
        if uploaded_file.name.lower().endswith(".pptx"):
            slides = extract_pptx_slides(uploaded_file)
        else:
            slides = extract_slides(uploaded_file)
        index_slides(collection, slides)
        st.session_state.indexed_file = uploaded_file.name
        st.session_state.total_slides = len(slides)
        st.success(f"{len(slides)} slides indexed successfully!")

    col1, col2 = st.columns([3, 1])
    with col1:
        topic_query = st.text_input("Enter topic or leave blank for general quiz:", placeholder="e.g., State Space Search")
    with col2:
        num_qs = st.slider("Questions", 5, 20, 5)
    st.caption("The quiz includes a balanced mix of Easy, Medium, and Hard questions.")
    
    if st.button("Prepare Practice Quiz Deck"):
        if not api_key:
            st.error("Missing GEMINI_API_KEY in .env!")
        else:
            with st.spinner(f"Retrieving slides & generating {num_qs} questions..."):
                try:
                    context = search_slides(
                        collection,
                        topic_query,
                        st.session_state.total_slides,
                        num_qs,
                    )
                    deck = generate_quiz_deck(
                        api_key,
                        context,
                        num_qs,
                        topic=topic_query,
                    )
                    quiz_id = create_quiz(deck, topic_query, uploaded_file.name)
                    st.session_state.current_deck = deck
                    st.session_state.current_quiz_id = quiz_id
                    st.session_state.quiz_mode = "initial"
                    st.session_state.retrieved_content = context
                except Exception as e:
                    st.error(f"Error generating quiz deck: {e}")

# 6. Render Quiz Deck
if st.session_state.current_deck and st.session_state.current_quiz_id:
    deck = st.session_state.current_deck.get("questions", [])
    attempts_by_question = get_quiz_attempts(st.session_state.current_quiz_id)
    first_attempt_results = [
        attempts[0]
        for attempts in attempts_by_question.values()
        if attempts
    ]
    first_answered = len(first_attempt_results)
    first_correct = sum(answer["is_correct"] for answer in first_attempt_results)
    missed_questions = [
        index
        for index, attempts in attempts_by_question.items()
        if attempts and not attempts[-1]["is_correct"]
    ]

    st.markdown("---")
    if st.session_state.quiz_mode == "retry":
        st.markdown("### Retry Missed Questions")
        if st.button("Back to full quiz"):
            st.session_state.quiz_mode = "initial"
            st.rerun()
        if not missed_questions:
            st.success("All missed questions have been answered correctly.")
        for idx in missed_questions:
            quiz = deck[idx]
            st.markdown(
                f"### Q{idx+1} · {quiz.get('difficulty', 'N/A')}: "
                f"{quiz['question']}"
            )
            previous_attempts = attempts_by_question[idx]
            st.caption(
                f"Previous answer: {previous_attempts[-1]['selected_answer']}"
            )
            choice = st.radio(
                f"Choose an answer for retry Q{idx+1}:",
                quiz["options"],
                index=None,
                key=(
                    f"retry_choice_unselected_{st.session_state.current_quiz_id}_"
                    f"{idx}_{len(previous_attempts)}"
                ),
            )
            submit_retry = st.button(
                f"Submit retry Q{idx+1}",
                key=f"retry_submit_{idx}",
                disabled=choice is None,
            )
            if submit_retry and choice is not None:
                try:
                    record_answer(
                        st.session_state.current_quiz_id,
                        idx,
                        choice,
                        is_retry=True,
                    )
                    st.rerun()
                except ValueError as error:
                    st.error(f"Could not save retry answer: {error}")
            with st.popover(f"View explanation for Q{idx+1}"):
                st.write(f"**Explanation:** {quiz['explanation']}")
                st.caption(f"Source: Slide {quiz['slide_number']}")
    else:
        st.markdown(f"### Practice Quiz ({len(deck)} Questions)")
        st.progress(
            first_answered / len(deck) if deck else 0,
            text=f"{first_answered} of {len(deck)} answered",
        )

        if first_answered == len(deck) and deck:
            accuracy = first_correct / len(deck)
            st.metric("First-attempt score", f"{first_correct} / {len(deck)}")
            if accuracy >= 0.8:
                st.success("Readiness estimate: Strong performance on this quiz.")
            elif accuracy >= 0.5:
                st.info("Readiness estimate: Developing; review missed topics.")
            else:
                st.warning("Readiness estimate: Needs more review.")
            st.caption(
                "This is a rough quiz-based indicator, not a guarantee of exam readiness."
            )

        if missed_questions and st.button(
            f"Retry missed questions ({len(missed_questions)})"
        ):
            st.session_state.quiz_mode = "retry"
            st.rerun()

        try:
            study_guide_pdf = create_study_guide_pdf(st.session_state.current_deck)
            st.download_button(
                "Download Study Guide (PDF)",
                data=study_guide_pdf,
                file_name="practice_quiz_study_guide.pdf",
                mime="application/pdf",
            )
        except Exception as e:
            st.error(f"Could not create the PDF study guide: {e}")

        for idx, quiz in enumerate(deck):
            st.markdown(
                f"### Q{idx+1} · {quiz.get('difficulty', 'N/A')}: "
                f"{quiz['question']}"
            )
            question_attempts = attempts_by_question.get(idx, [])
            if not question_attempts:
                choice = st.radio(
                    f"Choose an answer for Q{idx+1}:",
                    quiz["options"],
                    index=None,
                    key=(
                        f"quiz_choice_unselected_"
                        f"{st.session_state.current_quiz_id}_{idx}"
                    ),
                )
                submit_answer = st.button(
                    f"Submit Q{idx+1}",
                    key=f"submit_{idx}",
                    disabled=choice is None,
                )
                if submit_answer and choice is not None:
                    try:
                        record_answer(
                            st.session_state.current_quiz_id,
                            idx,
                            choice,
                        )
                        st.rerun()
                    except ValueError as error:
                        st.error(f"Could not save answer: {error}")
            else:
                first_answer = question_attempts[0]
                if first_answer["is_correct"]:
                    st.success("Correct on the first attempt.")
                else:
                    st.error(
                        f"Incorrect on the first attempt. Your answer: "
                        f"{first_answer['selected_answer']}"
                    )
                st.write(f"Correct answer: **{quiz['correct_answer']}**")
                if len(question_attempts) > 1:
                    st.caption(
                        f"Retry attempts: {len(question_attempts) - 1}; "
                        f"latest result: "
                        f"{'correct' if question_attempts[-1]['is_correct'] else 'incorrect'}"
                    )

            with st.popover(f"View Slide Citation & Explanation (Q{idx+1})"):
                st.write(f"**Explanation:** {quiz['explanation']}")
                st.caption(f"Source: Slide {quiz['slide_number']}")
            st.markdown("---")

        if first_answered == len(deck) and deck:
            boss_battle = st.session_state.current_deck.get("boss_battle")
            if boss_battle:
                st.markdown("### ⚔️ Boss Battle · Bonus Challenge")
                st.caption(
                    "Connect the ideas and take your shot. This challenge is "
                    "separate from your quiz score."
                )
                boss_attempt = get_boss_battle_attempt(
                    st.session_state.current_quiz_id
                )
                st.markdown(boss_battle["question"])
                if boss_attempt is None:
                    boss_choice = st.radio(
                        "Choose your answer for the Boss Battle:",
                        boss_battle["options"],
                        index=None,
                        key=(
                            f"boss_choice_unselected_"
                            f"{st.session_state.current_quiz_id}"
                        ),
                    )
                    submit_boss_battle = st.button(
                        "Take on the Boss Battle",
                        key=f"boss_submit_{st.session_state.current_quiz_id}",
                        disabled=boss_choice is None,
                    )
                    if submit_boss_battle and boss_choice is not None:
                        try:
                            record_boss_battle_answer(
                                st.session_state.current_quiz_id,
                                boss_choice,
                            )
                            st.rerun()
                        except ValueError as error:
                            st.error(f"Could not save Boss Battle answer: {error}")
                else:
                    if boss_attempt["is_correct"]:
                        st.success("Boss defeated! You connected the concepts.")
                    else:
                        st.error(
                            f"The Boss wins this round. Your answer: "
                            f"{boss_attempt['selected_answer']}"
                        )
                    st.write(
                        f"Boss answer: **{boss_battle['correct_answer']}**"
                    )
                    st.write(f"**Why:** {boss_battle['explanation']}")
                    st.caption(f"Source: Slide {boss_battle['slide_number']}")
st.markdown("___")
st.caption("Created by Abebe, Bilal, Matilda, and Onur")