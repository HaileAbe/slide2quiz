import base64
import hashlib
import io
import os
from pathlib import Path
from time import perf_counter
from uuid import uuid4

import httpx
import streamlit as st
from dotenv import load_dotenv

from app_auth import is_authorized_developer
from parser import extract_docx_sections, extract_slides, extract_pptx_slides
from vector_store import (
    delete_chroma_collection,
    get_chroma_client,
    get_chroma_collection,
    index_slides,
    search_slides,
)
from quiz_gen import ModelsTemporarilyUnavailableError, generate_quiz_deck
from exporter import create_study_guide_pdf
from progress_store import (
    create_quiz,
    get_boss_battle_attempt,
    get_exam_draft_answers,
    get_misconception_entries,
    get_progress_summary,
    get_quiz_attempts,
    initialize_progress_store,
    load_quiz,
    record_answer,
    record_boss_battle_answer,
    record_exam_submission,
    save_exam_draft_answers,
)
from saved_file_store import (
    SavedFile,
    delete_saved_files,
    download_saved_file,
    list_saved_files,
    upload_saved_file,
)

# 1. Load environment variables
load_dotenv()

# 2. Page Configuration
st.set_page_config(
    page_title="Slide2Quiz",
    page_icon=os.path.join(
        os.path.dirname(__file__), "assets", "slide2quiz-mark.svg"
    ),
)
is_logged_in = getattr(st.user, "is_logged_in", False)
if is_logged_in:
    user_id = getattr(st.user, "sub", None)
    if not isinstance(user_id, str) or not user_id:
        st.error("Google sign-in did not provide a valid account identifier.")
        st.stop()
    account_name = getattr(st.user, "name", None)
    account_email = getattr(st.user, "email", None)
    if not isinstance(account_name, str) or not account_name.strip():
        account_name = account_email if isinstance(account_email, str) else "Signed in"
else:
    st.session_state.setdefault("guest_user_id", f"guest:{uuid4().hex}")
    user_id = st.session_state["guest_user_id"]
    account_name = ""
    account_email = ""

api_key = os.getenv("GEMINI_API_KEY") or st.secrets.get("GEMINI_API_KEY")
supabase_url = os.getenv("SUPABASE_URL") or st.secrets.get("SUPABASE_URL")
supabase_service_key = (
    os.getenv("SUPABASE_SERVICE_ROLE_KEY")
    or st.secrets.get("SUPABASE_SERVICE_ROLE_KEY")
)
supabase_bucket = (
    os.getenv("SUPABASE_STORAGE_BUCKET")
    or st.secrets.get("SUPABASE_STORAGE_BUCKET")
    or "slide2quiz-course-files"
)
supabase_storage_configured = bool(supabase_url and supabase_service_key)
allowed_developer_email = st.secrets.get("DEVELOPER_EMAIL")
developer_details_enabled = (
    os.getenv("SLIDE2QUIZ_DEBUG_DETAILS") == "1"
    or st.secrets.get("SLIDE2QUIZ_DEBUG_DETAILS") == "1"
)
show_generation_details = developer_details_enabled and is_authorized_developer(
    st.user,
    allowed_developer_email,
)

st.markdown(
    """
    <style>
    .stApp {
        background: #f8f3ef;
        color: #302927;
    }
    .stApp header {
        background: transparent;
    }
    [data-testid="stMain"] {
        background: #f8f3ef;
    }
    [data-testid="stSidebar"] {
        background: #efe5de;
        border-right: 1px solid #e3d5cc;
    }
    .stMainBlockContainer {
        max-width: 1100px;
        padding-top: 2.25rem;
    }
    .stApp h1,
    .stApp h2,
    .stApp h3 {
        color: #302927;
        letter-spacing: -0.025em;
    }
    .stApp [data-testid="stMarkdownContainer"] p,
    .stApp label {
        color: #49413e;
    }
    .stApp [data-testid="stExpander"] details {
        background: #fffaf7;
        border: 1px solid #e8dcd4;
        border-radius: 12px;
    }
    .stApp [data-testid="stFileUploader"] {
        background: #fffaf7;
        border: 1px dashed #d8b8ac;
        border-radius: 14px;
        padding: 0.75rem;
    }
    .stApp [data-testid="stFileUploaderDropzoneInstructions"] {
        display: none;
    }
    .stApp [data-testid="stFileUploader"] [data-testid="stBaseButton-secondary"] {
        background: #b86153;
        border: 1px solid #b86153;
        border-radius: 10px;
        color: #fffaf7;
        font-size: 1.05rem;
        font-weight: 600;
        min-height: 3.25rem;
        padding: 0.8rem 1.5rem;
    }
    .stApp [data-testid="stFileUploader"] [data-testid="stBaseButton-secondary"]:hover {
        background: #9f4d42;
        border-color: #9f4d42;
        color: #fffaf7;
    }
    .stApp [data-testid="stFileUploader"] [data-testid="stBaseButton-secondary"] p {
        font-size: 1.1rem;
        font-weight: 700;
    }
    .stApp [data-testid="stBaseButton-primary"] button {
        background: #b86153;
        border: 1px solid #b86153;
        border-radius: 10px;
        color: #fffaf7;
    }
    .stApp [data-testid="stBaseButton-primary"] button:hover {
        background: #9f4d42;
        border-color: #9f4d42;
        color: #fffaf7;
    }
    .stApp [data-testid="stBaseButton-secondary"] button {
        border-color: #d7c5bb;
        border-radius: 10px;
        color: #55413b;
    }
    .stApp input,
    .stApp textarea {
        border-radius: 9px;
    }
    .stApp [role="radiogroup"] label {
        border-radius: 8px;
    }
    .brand-kicker {
        color: #a65347;
        font-size: 0.75rem;
        font-weight: 700;
        letter-spacing: 0.12em;
        margin-bottom: -0.5rem;
        text-transform: uppercase;
    }
    .brand-header {
        align-items: center;
        display: flex;
        gap: 1rem;
        margin-bottom: 0.5rem;
    }
    .brand-header img {
        flex: 0 0 64px;
        height: 64px;
        width: 64px;
    }
    .st-key-topbar [data-testid="stHorizontalBlock"] > div:nth-child(2)
    [data-testid="stButton"] {
        display: flex;
        justify-content: flex-end;
    }
    .brand-title {
        color: #302927;
        font-size: clamp(2.25rem, 5vw, 3.5rem);
        font-weight: 700;
        letter-spacing: -0.04em;
        line-height: 1.1;
        margin: 0;
    }
    .brand-subtitle {
        color: #6d5b54;
        font-size: 1.15rem;
        line-height: 1.6;
        margin: -1rem 0 2rem;
        max-width: 46rem;
    }
    .stMainBlockContainer > div[data-testid="stVerticalBlock"] {
        min-height: calc(100vh - 6rem);
        display: flex;
        flex-direction: column;
    }
    .stMainBlockContainer > div[data-testid="stVerticalBlock"]
    > div[data-testid="stElementContainer"]:has(.app-footer) {
        margin-top: auto;
    }
    .app-footer {
        border-top: 1px solid #e3d5cc;
        color: #82736d;
        font-size: 0.8rem;
        padding-top: 1rem;
    }
    </style>
    """,
    unsafe_allow_html=True,
)
logo_path = Path(__file__).parent / "assets" / "slide2quiz-mark.svg"
logo_data = base64.b64encode(logo_path.read_bytes()).decode("ascii")
with st.container(key="topbar"):
    brand_column, auth_column = st.columns([5, 2])
    with brand_column:
        st.markdown(
            f"""
            <div class="brand-header">
              <img src="data:image/svg+xml;base64,{logo_data}" alt="Slide2Quiz mascot">
              <div>
                <div class="brand-kicker">Your course materials, made practical</div>
                <h1 class="brand-title">Slide2Quiz</h1>
              </div>
            </div>
            """,
            unsafe_allow_html=True,
        )
    with auth_column:
        if is_logged_in:
            identity_column, button_column = st.columns([2, 1])
            with identity_column:
                st.markdown(f"**{account_name}**")
                if (
                    isinstance(account_email, str)
                    and account_email.strip()
                    and account_email.casefold() != account_name.casefold()
                ):
                    st.caption(account_email)
            with button_column:
                st.button("Sign out", key="topbar_signout", on_click=st.logout)
        else:
            st.button("Sign in", key="topbar_signin", on_click=st.login)
st.markdown(
    "<p class=\"brand-subtitle\">Less rereading. More ‘I get it now.’</p>",
    unsafe_allow_html=True,
)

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
def init_chroma_client():
    return get_chroma_client()

chroma_client = init_chroma_client()
st.session_state.setdefault("chroma_session_id", uuid4().hex)


def clear_uploaded_files() -> None:
    if st.session_state.pop("chroma_collection_created", False):
        delete_chroma_collection(
            chroma_client,
            st.session_state["chroma_session_id"],
        )
    st.session_state["chroma_session_id"] = uuid4().hex
    st.session_state["upload_widget_generation"] = (
        st.session_state.get("upload_widget_generation", 0) + 1
    )
    for key in (
        "indexed_upload_signature",
        "total_slides",
        "indexed_source_files",
        "indexed_source_label",
        "debug_extracted_source_units",
        "debug_retrieved_context",
        "generation_diagnostics",
        "generation_workflow_metrics",
    ):
        st.session_state.pop(key, None)
    st.session_state["loaded_saved_files"] = []


def render_saved_file_library(owner_id: str) -> None:
    if st.session_state.get("saved_library_owner") != owner_id:
        st.session_state["saved_library_owner"] = owner_id
        st.session_state["loaded_saved_files"] = []
        st.session_state.pop("saved_library_items", None)
        st.session_state.pop("saved_library_error", None)
        st.session_state.pop("saved_file_selection", None)
        st.session_state.pop("confirm_saved_file_deletion", None)

    with st.expander("Saved course files", expanded=False):
        if not supabase_storage_configured:
            st.info(
                "Saved files need Supabase Storage setup. See the README for "
                "the private-bucket and app-secrets configuration."
            )
            return

        if st.button("Refresh saved files", key="refresh_saved_files"):
            st.session_state.pop("saved_library_items", None)
            st.session_state.pop("saved_library_error", None)

        if "saved_library_items" not in st.session_state:
            try:
                st.session_state["saved_library_items"] = list_saved_files(
                    supabase_url,
                    supabase_service_key,
                    supabase_bucket,
                    owner_id,
                )
            except (httpx.HTTPError, ValueError) as error:
                st.session_state["saved_library_error"] = str(error)
                st.session_state["saved_library_items"] = []

        library_error = st.session_state.get("saved_library_error")
        if library_error:
            st.error(f"Could not load saved files: {library_error}")

        saved_files = st.session_state.get("saved_library_items", [])
        if not saved_files:
            st.caption("No saved course files yet.")
            return

        file_by_path = {saved_file.path: saved_file for saved_file in saved_files}
        selected_path = st.selectbox(
            "Choose a saved file",
            options=list(file_by_path),
            format_func=lambda path: (
                f"{file_by_path[path].name} · {path.split('/')[1][:8]}"
            ),
            key="saved_file_selection",
        )
        selected_file = file_by_path[selected_path]
        if selected_file.size is not None:
            st.caption(f"{selected_file.size / (1024 * 1024):.1f} MB")

        load_column, unload_column, delete_column = st.columns(3)
        if load_column.button("Load into this session", key="load_saved_file"):
            try:
                content = download_saved_file(
                    supabase_url,
                    supabase_service_key,
                    supabase_bucket,
                    owner_id,
                    selected_file.path,
                )
                loaded_files = st.session_state.get("loaded_saved_files", [])
                st.session_state["loaded_saved_files"] = [
                    item
                    for item in loaded_files
                    if item["path"] != selected_file.path
                ] + [
                    {
                        "name": selected_file.name,
                        "path": selected_file.path,
                        "content": content,
                    }
                ]
                st.success(f"Loaded {selected_file.name} for this session.")
            except (httpx.HTTPError, ValueError) as error:
                st.error(f"Could not load saved file: {error}")

        if unload_column.button("Unload from session", key="unload_saved_file"):
            st.session_state["loaded_saved_files"] = [
                item
                for item in st.session_state.get("loaded_saved_files", [])
                if item["path"] != selected_file.path
            ]
            st.success(f"Unloaded {selected_file.name} from this session.")

        confirm_delete = st.checkbox(
            "I understand deleting a saved file is permanent",
            key="confirm_saved_file_deletion",
        )
        if delete_column.button(
            "Delete saved file",
            key="delete_saved_file",
            disabled=not confirm_delete,
        ):
            try:
                delete_saved_files(
                    supabase_url,
                    supabase_service_key,
                    supabase_bucket,
                    owner_id,
                    [selected_file.path],
                )
                st.session_state["saved_library_items"] = [
                    item for item in saved_files if item.path != selected_path
                ]
                st.session_state["loaded_saved_files"] = [
                    item
                    for item in st.session_state.get("loaded_saved_files", [])
                    if item["path"] != selected_path
                ]
                st.success(f"Deleted {selected_file.name}.")
            except (httpx.HTTPError, ValueError) as error:
                st.error(f"Could not delete saved file: {error}")


def source_citation(question: dict, default_label: str) -> str:
    source_file = question.get("source_file", "")
    source_label = default_label
    if source_file:
        extension = source_file.lower().rsplit(".", 1)[-1]
        source_label = "Section" if extension == "docx" else "Slide"
        return (
            f"{source_file} · {source_label} "
            f"{question.get('slide_number', 'N/A')}"
        )
    return f"{source_label} {question.get('slide_number', 'N/A')}"


# 5. Persistent Study Progress
progress = get_progress_summary(user_id=user_id)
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
if is_logged_in:
    st.sidebar.caption("Progress is saved for your signed-in account on this app.")
else:
    st.sidebar.caption(
        "Guest progress is temporary for this browser session. Sign in to keep "
        "history with your account."
    )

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
        saved_quiz = load_quiz(
            quiz_options[selected_quiz_label],
            user_id=user_id,
        )
        if saved_quiz is None:
            st.sidebar.error("That saved quiz could not be found.")
        else:
            st.session_state.current_quiz_id = saved_quiz["quiz_id"]
            st.session_state.current_deck = saved_quiz["deck"]
            st.session_state.quiz_mode = "initial"
            st.rerun()

# 5. File Uploader Widget
st.session_state.setdefault("upload_widget_generation", 0)
if st.session_state.get("saved_library_owner") != user_id:
    st.session_state["saved_library_owner"] = user_id
    st.session_state["loaded_saved_files"] = []
    st.session_state.pop("saved_library_items", None)
    st.session_state.pop("saved_library_error", None)
    st.session_state.pop("saved_file_selection", None)
    st.session_state.pop("confirm_saved_file_deletion", None)

if is_logged_in:
    render_saved_file_library(user_id)
else:
    st.caption("Sign in to save course files for reuse in future sessions.")

uploaded_files = st.file_uploader(
    "Upload lecture files",
    type=["pdf", "pptx", "docx"],
    accept_multiple_files=True,
    key=f"lecture_uploads_{st.session_state.upload_widget_generation}",
)
loaded_saved_files = st.session_state.get("loaded_saved_files", [])
active_documents = [
    {
        "name": uploaded_file.name,
        "content": uploaded_file.getvalue(),
        "source_key": (
            "upload:"
            + hashlib.sha256(uploaded_file.getvalue()).hexdigest()
        ),
    }
    for uploaded_file in uploaded_files or []
]
active_documents.extend(
    {
        "name": saved_file["name"],
        "content": saved_file["content"],
        "source_key": f"saved:{saved_file['path']}",
    }
    for saved_file in loaded_saved_files
)

if len(active_documents) > 1:
    st.button(
        "Clear all selected files",
        key="clear_uploaded_files",
        on_click=clear_uploaded_files,
        help="Remove current uploads and loaded saved files from this session.",
    )
st.caption("Select one or more PDFs, PowerPoints, or Word documents.")

if not active_documents and st.session_state.get("chroma_collection_created"):
    clear_uploaded_files()

if active_documents:
    collection = get_chroma_collection(
        chroma_client,
        st.session_state["chroma_session_id"],
    )
    st.session_state["chroma_collection_created"] = True
    upload_signature = tuple(
        sorted(
            (document["name"], document["source_key"])
            for document in active_documents
        )
    )
    if st.session_state.get("indexed_upload_signature") != upload_signature:
        if show_generation_details:
            st.session_state.pop("debug_retrieved_context", None)
            st.session_state.pop("generation_diagnostics", None)
            st.session_state.pop("generation_workflow_metrics", None)
        index_slides(collection, [])
        source_units = []
        files_without_text = []
        with st.container(border=True):
            st.subheader("Preparing your course files")
            progress_status = st.empty()
            progress_bar = st.progress(
                0,
                text=f"Reading file 1 of {len(active_documents)}...",
            )
            readable_source_files = []
            for index, document in enumerate(active_documents, start=1):
                progress_status.write(
                    f"Reading **{document['name']}** ({index} of "
                    f"{len(active_documents)}). Large files may take a little while."
                )
                file_extension = document["name"].lower().rsplit(".", 1)[-1]
                source_label = "Section" if file_extension == "docx" else "Slide"
                file_content = io.BytesIO(document["content"])
                if file_extension == "pptx":
                    extracted_units = extract_pptx_slides(file_content)
                elif file_extension == "docx":
                    extracted_units = extract_docx_sections(file_content)
                else:
                    extracted_units = extract_slides(file_content)

                if not extracted_units:
                    files_without_text.append(document["name"])
                else:
                    readable_source_files.append(document["name"])
                    source_units.extend(
                        {
                            **unit,
                            "source_file": document["name"],
                            "source_label": source_label,
                        }
                        for unit in extracted_units
                    )
                progress_bar.progress(
                    0.7 * index / len(active_documents),
                    text=f"Read {index} of {len(active_documents)} files",
                )

            if show_generation_details:
                st.session_state["debug_extracted_source_units"] = source_units

            if source_units:
                progress_status.write(
                    "Building the searchable index from extracted course text..."
                )
                progress_bar.progress(
                    0.8,
                    text="Building searchable index...",
                )
                index_slides(collection, source_units)
                st.session_state.indexed_upload_signature = upload_signature
                st.session_state.total_slides = len(source_units)
                st.session_state.indexed_source_files = readable_source_files
                source_labels = {
                    unit["source_label"] for unit in source_units
                }
                st.session_state.indexed_source_label = (
                    source_labels.pop()
                    if len(source_labels) == 1
                    else "source unit"
                )
                progress_bar.progress(
                    1.0,
                    text="File preparation complete",
                )
                progress_status.write(
                    f"Ready: indexed {len(source_units)} source units from "
                    f"{len(active_documents) - len(files_without_text)} files."
                )
                st.success(
                    f"Indexed {len(source_units)} source units from "
                    f"{len(active_documents) - len(files_without_text)} files."
                )
                if files_without_text:
                    st.warning(
                        "No readable text was found in: "
                        + ", ".join(files_without_text)
                    )
            else:
                progress_bar.progress(
                    1.0,
                    text="File reading complete",
                )
                progress_status.error(
                    "No readable text was found in the selected files."
                )
                st.error(
                    "No readable text was found in the selected files. "
                    "Try text-based PDFs, PowerPoint slides, or Word documents."
                )

    if uploaded_files and is_logged_in and supabase_storage_configured:
        if st.button("Save uploaded files to my library"):
            for uploaded_file in uploaded_files:
                try:
                    saved_file = upload_saved_file(
                        supabase_url,
                        supabase_service_key,
                        supabase_bucket,
                        user_id,
                        uploaded_file.name,
                        uploaded_file.getvalue(),
                    )
                except (httpx.HTTPError, ValueError) as error:
                    st.error(f"Could not save {uploaded_file.name}: {error}")
                else:
                    saved_items = st.session_state.get("saved_library_items", [])
                    st.session_state["saved_library_items"] = [
                        *saved_items,
                        saved_file,
                    ]
                    st.success(f"Saved {uploaded_file.name} to your library.")

    uploads_indexed = (
        st.session_state.get("indexed_upload_signature") == upload_signature
    )
    num_qs = st.slider("Questions", 5, 30, 5)
    st.caption("The quiz includes a balanced mix of Easy, Medium, and Hard questions.")
    selected_path = st.radio(
        "Choose how you want to study",
        ["Practice Quiz", "Exam Simulation", "Scenario Lab"],
        horizontal=True,
        captions=[
            "Regular questions with feedback after each answer.",
            "Regular questions; see results after submitting the whole quiz.",
            "Real-world decision scenarios with feedback after each answer.",
        ],
        help=(
            "Scenario Lab uses short hypothetical situations to practice applying "
            "concepts from your uploaded material."
        ),
    )
    study_modes = {
        "Practice Quiz": "practice",
        "Exam Simulation": "exam",
        "Scenario Lab": "scenario_lab",
    }
    
    if st.button(f"Prepare {selected_path}", disabled=not uploads_indexed):
        if not api_key:
            st.error("Missing GEMINI_API_KEY in .env!")
        else:
            workflow_started_at = perf_counter()
            workflow_metrics: dict[str, float | int | str | None] = {
                "status": "in_progress",
                "retrieval_seconds": None,
                "generation_and_validation_seconds": None,
                "database_save_seconds": None,
            }
            diagnostics: list[dict[str, object]] = []
            if show_generation_details:
                st.session_state["generation_diagnostics"] = diagnostics
                st.session_state["generation_workflow_metrics"] = workflow_metrics
            with st.spinner(f"Retrieving source content & generating {num_qs} questions..."):
                workflow_succeeded = False
                try:
                    stage_started_at = perf_counter()
                    try:
                        context = search_slides(
                            collection,
                            "",
                            st.session_state.total_slides,
                            num_qs,
                            source_label=st.session_state.indexed_source_label,
                        )
                    finally:
                        workflow_metrics["retrieval_seconds"] = round(
                            perf_counter() - stage_started_at, 3
                        )
                    if show_generation_details:
                        st.session_state["debug_retrieved_context"] = context
                    stage_started_at = perf_counter()
                    try:
                        deck = generate_quiz_deck(
                            api_key,
                            context,
                            num_qs,
                            source_label=st.session_state.indexed_source_label,
                            scenario_mode=selected_path == "Scenario Lab",
                            diagnostics=(
                                diagnostics if show_generation_details else None
                            ),
                        )
                    finally:
                        workflow_metrics[
                            "generation_and_validation_seconds"
                        ] = round(perf_counter() - stage_started_at, 3)
                    deck["study_mode"] = study_modes[selected_path]
                    deck["source_label"] = st.session_state.indexed_source_label
                    deck["source_files"] = st.session_state.indexed_source_files
                    stage_started_at = perf_counter()
                    try:
                        quiz_id = create_quiz(
                            deck,
                            "",
                            ", ".join(st.session_state.indexed_source_files),
                            user_id=user_id,
                        )
                    finally:
                        workflow_metrics["database_save_seconds"] = round(
                            perf_counter() - stage_started_at, 3
                        )
                    st.session_state.current_deck = deck
                    st.session_state.current_quiz_id = quiz_id
                    st.session_state.quiz_mode = "initial"
                    st.session_state.retrieved_content = context
                    workflow_succeeded = True
                except ModelsTemporarilyUnavailableError as error:
                    st.warning(str(error))
                except Exception as e:
                    st.error(f"Error generating quiz deck: {e}")
                finally:
                    if show_generation_details:
                        workflow_metrics["status"] = (
                            "succeeded" if workflow_succeeded else "failed"
                        )
                        workflow_metrics["total_seconds"] = round(
                            perf_counter() - workflow_started_at, 3
                        )
                        workflow_metrics["api_call_count"] = len(diagnostics)
                        st.session_state["generation_workflow_metrics"] = (
                            workflow_metrics.copy()
                        )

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

with st.expander("🧠 Misconception Museum"):
    st.caption(
        "A review shelf of answers you missed, with the correct answer and "
        "source. It records mistakes; it does not guess why they happened."
    )
    misconception_entries = get_misconception_entries(user_id=user_id)
    if misconception_entries:
        for entry in misconception_entries:
            citation = source_citation(
                {
                    "source_file": entry.get("source_file", ""),
                    "slide_number": entry["source_number"],
                },
                entry["source_label"],
            )
            st.markdown(f"**{entry['topic']} · {citation}**")
            st.write(entry["question"])
            st.error(
                "Missed answer"
                + ("s" if entry["miss_count"] > 1 else "")
                + ": "
                + "; ".join(entry["wrong_answers"])
            )
            st.success(f"Correct answer: {entry['correct_answer']}")
            st.write(f"**Why:** {entry['explanation']}")
            if entry["miss_count"] > 1:
                st.caption(f"Missed {entry['miss_count']} times in this quiz.")
            st.markdown("---")
    else:
        st.info("No missed answers yet. Your review shelf will appear here.")

if show_generation_details and st.session_state.get(
    "debug_extracted_source_units"
) is not None:
    with st.expander("Developer: generation details", expanded=False):
        st.caption(
            "Local diagnostic view. Source text and prompts may contain course "
            "material. Details remain in this Streamlit session and are not "
            "written to SQLite or application logs. API keys are not displayed."
        )
        extracted_units = st.session_state["debug_extracted_source_units"]
        if extracted_units:
            unit_index = st.selectbox(
                "Indexed source unit",
                range(len(extracted_units)),
                format_func=lambda index: (
                    f"{extracted_units[index].get('source_file', 'Uploaded file')} · "
                    f"{extracted_units[index].get('source_label', 'Source')} "
                    f"{extracted_units[index]['slide_number']}"
                ),
                key="debug_source_unit_index",
            )
            st.text_area(
                "Extracted text passed to the index",
                value=extracted_units[unit_index]["text"],
                height=260,
                disabled=True,
                key=f"debug_extracted_text_{unit_index}",
            )
        else:
            st.info("No readable source text was extracted from these files.")

        st.markdown("#### Retrieved text sent for generation")
        retrieved_context = st.session_state.get("debug_retrieved_context")
        if retrieved_context:
            st.text_area(
                "Retrieved context",
                value=retrieved_context,
                height=300,
                disabled=True,
                key="debug_retrieved_context_view",
            )
        else:
            st.info("Generate a quiz to inspect the retrieved context.")

        st.markdown("#### Workflow performance")
        workflow_metrics = st.session_state.get("generation_workflow_metrics")
        if workflow_metrics:
            st.caption(
                f"Last run: {workflow_metrics['status']}. End-to-end time is "
                "measured from clicking Prepare through saving the quiz."
            )
            metric_columns = st.columns(4)
            for column, label, key in zip(
                metric_columns,
                (
                    "Retrieval",
                    "Generation + validation",
                    "Database save",
                    "End-to-end",
                ),
                (
                    "retrieval_seconds",
                    "generation_and_validation_seconds",
                    "database_save_seconds",
                    "total_seconds",
                ),
            ):
                value = workflow_metrics.get(key)
                column.metric(
                    label,
                    f"{value:.2f} s" if isinstance(value, (int, float)) else "—",
                )
            st.caption(
                f"Gemini API calls: {workflow_metrics.get('api_call_count', 0)}"
            )
        else:
            st.info("Generate a quiz to inspect workflow performance.")

        st.markdown("#### Gemini request and response")
        st.caption(
            "TTFT is time until the first non-empty text chunk. Generation time "
            "runs from that text to stream completion; output tokens/second is "
            "an approximate rate. Streamlit reuses the Chroma client, but app "
            "cache hit/miss counts aren't tracked. The app doesn't cache quiz "
            "responses or configure Gemini context caching; cached tokens "
            "appear only if Gemini reports them."
        )
        generation_diagnostics = st.session_state.get(
            "generation_diagnostics", []
        )
        if generation_diagnostics:
            for index, event in enumerate(generation_diagnostics, start=1):
                with st.expander(
                    f"Call {index}: {event['model']} — {event['status']}"
                ):
                    st.json(
                        {
                            key: event[key]
                            for key in (
                                "status",
                                "error_type",
                                "status_code",
                                "streaming",
                                "duration_seconds",
                                "ttft_seconds",
                                "generation_seconds",
                                "output_tokens_per_second",
                                "request_config",
                                "usage",
                            )
                            if key in event
                        }
                    )
                    st.text_area(
                        "Prompt sent to the model",
                        value=str(event["request_prompt"]),
                        height=300,
                        disabled=True,
                        key=f"debug_request_{index}",
                    )
                    if "response_text" in event:
                        st.text_area(
                            "Raw model response",
                            value=str(event["response_text"]),
                            height=300,
                            disabled=True,
                            key=f"debug_response_{index}",
                        )
        else:
            st.info("Generate a quiz to inspect the Gemini request and response.")

# 6. Render Quiz Deck
if st.session_state.current_deck and st.session_state.current_quiz_id:
    deck = st.session_state.current_deck.get("questions", [])
    source_label = st.session_state.current_deck.get("source_label", "Slide")
    attempts_by_question = get_quiz_attempts(
        st.session_state.current_quiz_id,
        user_id=user_id,
    )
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
            st.caption(f"Q{idx+1} · {quiz.get('difficulty', 'N/A')}")
            st.markdown(f"**{quiz['question']}**")
            previous_attempts = attempts_by_question[idx]
            st.caption(
                f"Previous answer: {previous_attempts[-1]['selected_answer']}"
            )
            choice = st.radio(
                f"Select one answer:",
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
                        user_id=user_id,
                    )
                    st.rerun()
                except ValueError as error:
                    st.error(f"Could not save retry answer: {error}")
            with st.popover(f"View explanation for Q{idx+1}"):
                st.write(f"**Explanation:** {quiz['explanation']}")
                st.caption(f"Source: {source_citation(quiz, source_label)}")
    elif st.session_state.current_deck.get("study_mode") == "exam":
        exam_draft = get_exam_draft_answers(
            st.session_state.current_quiz_id,
            user_id=user_id,
        )
        exam_submitted = bool(deck) and first_answered == len(deck)
        st.markdown(f"### Exam Mode ({len(deck)} Questions)")

        if exam_submitted:
            accuracy = first_correct / len(deck)
            st.progress(1.0, text=f"{len(deck)} of {len(deck)} submitted")
            st.metric("Exam score", f"{first_correct} / {len(deck)}")
            if accuracy >= 0.8:
                st.success("Readiness estimate: Strong performance on this quiz.")
            elif accuracy >= 0.5:
                st.info("Readiness estimate: Developing; review missed topics.")
            else:
                st.warning("Readiness estimate: Needs more review.")
            st.caption(
                "This is a rough quiz-based indicator, not a guarantee of exam readiness."
            )
        else:
            st.progress(
                len(exam_draft) / len(deck) if deck else 0,
                text=f"{len(exam_draft)} of {len(deck)} answered",
            )
            st.info(
                "Your answers are saved as you go. Submit the whole exam to see "
                "your score and explanations."
            )

        selected_exam_answers = {}
        for idx, quiz in enumerate(deck):
            st.caption(f"Q{idx+1} · {quiz.get('difficulty', 'N/A')}")
            st.markdown(f"**{quiz['question']}**")
            if exam_submitted:
                answer = attempts_by_question[idx][0]
                if answer["is_correct"]:
                    st.success("Correct.")
                else:
                    st.error(f"Your answer: {answer['selected_answer']}")
                st.write(f"Correct answer: **{quiz['correct_answer']}**")
                st.write(f"**Explanation:** {quiz['explanation']}")
                st.caption(f"Source: {source_citation(quiz, source_label)}")
            else:
                previous_draft = exam_draft.get(idx)
                initial_index = (
                    quiz["options"].index(previous_draft)
                    if previous_draft in quiz["options"]
                    else None
                )
                choice = st.radio(
                    f"Select one answer:",
                    quiz["options"],
                    index=initial_index,
                    key=f"exam_choice_{st.session_state.current_quiz_id}_{idx}",
                )
                if choice is not None:
                    selected_exam_answers[idx] = choice
            st.markdown("---")

        if exam_submitted:
            if missed_questions and st.button(
                f"Review missed questions ({len(missed_questions)})"
            ):
                st.session_state.quiz_mode = "retry"
                st.rerun()

            try:
                study_guide_pdf = create_study_guide_pdf(
                    st.session_state.current_deck
                )
                st.download_button(
                    "Download Study Guide (PDF)",
                    data=study_guide_pdf,
                    file_name="practice_quiz_study_guide.pdf",
                    mime="application/pdf",
                )
            except Exception as error:
                st.error(f"Could not create the PDF study guide: {error}")

            boss_battle = st.session_state.current_deck.get("boss_battle")
            if boss_battle:
                st.markdown("### ⚔️ Boss Battle · Bonus Challenge")
                st.caption(
                    "Connect the ideas and take your shot. This challenge is "
                    "separate from your exam score."
                )
                boss_attempt = get_boss_battle_attempt(
                    st.session_state.current_quiz_id,
                    user_id=user_id,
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
                                user_id=user_id,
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
                    st.write(f"Boss answer: **{boss_battle['correct_answer']}**")
                    st.write(f"**Why:** {boss_battle['explanation']}")
                    st.caption(
                        f"Source: {source_citation(boss_battle, source_label)}"
                    )
        else:
            save_exam_draft_answers(
                st.session_state.current_quiz_id,
                selected_exam_answers,
                user_id=user_id,
            )
            submit_exam = st.button(
                "Submit Exam",
                key=f"submit_exam_{st.session_state.current_quiz_id}",
                disabled=len(selected_exam_answers) != len(deck),
            )
            if submit_exam:
                try:
                    record_exam_submission(
                        st.session_state.current_quiz_id,
                        selected_exam_answers,
                        user_id=user_id,
                    )
                    st.rerun()
                except ValueError as error:
                    st.error(f"Could not submit exam: {error}")
    else:
        quiz_title = (
            "Scenario Lab"
            if st.session_state.current_deck.get("study_mode") == "scenario_lab"
            else "Practice Quiz"
        )
        st.markdown(f"### {quiz_title} ({len(deck)} Questions)")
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
            st.caption(f"Q{idx+1} · {quiz.get('difficulty', 'N/A')}")
            st.markdown(f"**{quiz['question']}**")
            question_attempts = attempts_by_question.get(idx, [])
            if not question_attempts:
                choice = st.radio(
                    f"Select one answer:",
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
                            user_id=user_id,
                        )
                        st.rerun()
                    except ValueError as error:
                        st.error(f"Could not save answer: {error}")
            else:
                first_answer = question_attempts[0]
                if first_answer["is_correct"]:
                    st.success("Correct on the first attempt.")
                else:
                    st.warning(
                        f"Not quite yet. Your first answer: "
                        f"{first_answer['selected_answer']}"
                    )
                st.write(f"Correct answer: **{quiz['correct_answer']}**")
                if len(question_attempts) > 1:
                    st.caption(
                        f"Retry attempts: {len(question_attempts) - 1}; "
                        f"latest result: "
                        f"{'correct' if question_attempts[-1]['is_correct'] else 'incorrect'}"
                    )

            with st.popover(f"View Source Citation & Explanation (Q{idx+1})"):
                st.write(f"**Explanation:** {quiz['explanation']}")
                st.caption(f"Source: {source_citation(quiz, source_label)}")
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
                    st.session_state.current_quiz_id,
                    user_id=user_id,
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
                                user_id=user_id,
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
                    st.caption(
                        f"Source: {source_citation(boss_battle, source_label)}"
                    )
st.markdown(
    '<div class="app-footer">Created by Abebe, Bilal, Matilda, and Onur</div>',
    unsafe_allow_html=True,
)