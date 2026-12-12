import json
import os
import streamlit as st
from dotenv import load_dotenv

from parser import extract_slides
from vector_store import get_chroma_collection, index_slides, search_slides
from quiz_gen import generate_quiz_deck
from exporter import create_study_guide_pdf

# 1. Load environment variables
load_dotenv()
api_key = os.getenv("GEMINI_API_KEY")

# 2. Page Configuration
st.set_page_config(page_title="Exam Prep Agent", page_icon="📚")
st.title("📚 Lecture-Grounded Exam Prep Agent")

# 3. Session State Initialization
if "current_deck" not in st.session_state:
    st.session_state.current_deck = None
if "score" not in st.session_state:
    st.session_state.score = 0
if "total_questions" not in st.session_state:
    st.session_state.total_questions = 0

# 4. Initialize ChromaDB
@st.cache_resource
def init_chroma():
    return get_chroma_collection()

collection = init_chroma()

# 5. File Uploader Widget
uploaded_file = st.file_uploader("Upload Lecture Slide Deck (PDF)", type=["pdf"])

if uploaded_file is not None:
    if "indexed_file" not in st.session_state or st.session_state.indexed_file != uploaded_file.name:
        slides = extract_slides(uploaded_file)
        index_slides(collection, slides)
        st.session_state.indexed_file = uploaded_file.name
        st.session_state.total_slides = len(slides)
        st.success(f"Indexed **#{len(slides)} slides** into ChromaDB vector storage!")

    col1, col2 = st.columns([3, 1])
    with col1:
        topic_query = st.text_input("Enter topic or leave blank for general quiz:", placeholder="e.g., State Space Search")
    with col2:
        num_qs = st.slider("Questions", 10, 20, 10)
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
                    st.session_state.current_deck = generate_quiz_deck(api_key, context, num_qs)
                    st.session_state.retrieved_content = context
                except Exception as e:
                    st.error(f"Error generating quiz deck: {e}")

    # 6. Render Quiz Deck
    if st.session_state.current_deck: 
        deck = st.session_state.current_deck.get("questions", [])
        st.markdown("---")
        st.markdown(f"### Practice Quiz Deck ({len(deck)} Questions)")
        st.download_button(
            "Download Quiz Data (JSON)",
            data=json.dumps(st.session_state.current_deck, indent=2),
            file_name="practice_quiz.json",
            mime="application/json",
        )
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
            user_choice = st.radio(f"Choose answer for Q{idx+1}:", quiz["options"], key=f"quiz_choice_{idx}")
            
            if st.button(f"Submit Q{idx+1}", key=f"submit_{idx}"):
                st.session_state.total_questions += 1
                if user_choice == quiz["correct_answer"]:
                    st.success("܅ **Correct!** Great job.")
                    st.session_state.score += 1
                else:
                    st.error(f"❌ **Incorrect.** The correct answer was: **{quiz['correct_answer']}**")
            
            with st.popover(f"�M View Slide Citation & Explanation (Q{idx+1})"):
                st.write(f"**Explanation:** {quiz['explanation']}")
                st.caption(f"Source: Slide {quiz['slide_number']}")
            st.markdown("---")    # Sidebar Scoreboard
    st.sidebar.markdown("### 📊 Score Tracker")
    st.sidebar.metric("Current Score", f"{st.session_state.score} / {st.session_state.total_questions}")
