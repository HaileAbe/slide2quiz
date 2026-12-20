# Slide2Quiz

**Less rereading. More “I get it now.”**

Slide2Quiz turns course materials into a cited, interactive quiz so students can
practise concepts instead of rereading slides.

- **Live demo:** [slide2quiz.streamlit.app](https://slide2quiz.streamlit.app)
- **Source code:** [github.com/HaileAbe/slide2quiz](https://github.com/HaileAbe/slide2quiz)

## What it does

1. Upload one or more PDF, PowerPoint (`.pptx`), or Word (`.docx`) course files.
2. Choose 5–30 questions and select a study mode. Questions cover the main
   subject concepts in the uploaded material.
3. Slide2Quiz extracts the text, retrieves relevant source units, and asks Gemini
   to generate multiple-choice questions with explanations and source citations.
4. Review the quiz, track progress, and download a PDF study guide.

Each regular question has four answer choices and a difficulty level: Easy,
Medium, or Hard. A separate, harder Boss Battle is included with each generated
quiz. Correct answer positions are shuffled and balanced across the quiz to
avoid a predictable answer-letter pattern.

## Study modes

- **Practice Quiz:** Answer one question at a time and see feedback immediately.
- **Exam Simulation:** Answer the quiz before seeing the results; draft answers
  are saved so you can resume.
- **Scenario Lab:** Practise applying course concepts to hypothetical,
  real-world decisions, with feedback after each answer.

The app also includes saved-quiz history, progress summaries, and a
Misconception Museum that collects missed questions with their correct answers,
explanations, and citations.

## Run locally

### Requirements

- Python 3.11 (the version used for project development and tests)
- A Google Gemini API key

### Setup

Clone the repository and create a virtual environment:

```bash
git clone https://github.com/HaileAbe/slide2quiz.git
cd slide2quiz
python3.11 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
pip install -r requirements.txt
```

Create a local `.env` file from the example and add your API key:

```bash
cp .env.example .env
```

Open `.env` and replace the placeholder value for `GEMINI_API_KEY`. The `.env`
file is ignored by Git; **do not commit or share your real API key**.

### Optional Google sign-in

You can use the app without signing in. Google sign-in is optional and lets you
keep quiz history with your account across browser sessions. To enable it,
create an OAuth client in Google Cloud with the authorized redirect URI
`http://localhost:8501/oauth2callback`, then create `.streamlit/secrets.toml`
locally:

```toml
[auth]
redirect_uri = "http://localhost:8501/oauth2callback"
cookie_secret = "a-long-random-secret"
client_id = "your-google-oauth-client-id"
client_secret = "your-google-oauth-client-secret"
server_metadata_url = "https://accounts.google.com/.well-known/openid-configuration"
```

Use a unique, randomly generated `cookie_secret`. The secrets file is ignored
by Git; never commit or share OAuth credentials or cookie secrets.

### Private developer inspector

The generation inspector is hidden unless it is explicitly enabled and the
signed-in Google account has a verified email matching `DEVELOPER_EMAIL`.
For local use, add your account email to `.streamlit/secrets.toml` and set
`SLIDE2QUIZ_DEBUG_DETAILS=1` in `.env`. For Streamlit Community Cloud, add
these top-level entries to the app's Secrets:

```toml
DEVELOPER_EMAIL = "your-google-email@example.com"
SLIDE2QUIZ_DEBUG_DETAILS = "1"
```

Only the account matching the verified email can view extracted course content,
prompts, model responses, and performance diagnostics in the inspector. The
diagnostics include retrieval, generation/validation, save, and end-to-end
timings; per Gemini call they include time to first text, stream duration,
token usage, and cached-content tokens when reported by Gemini. The app does
not cache generated quizzes or configure Gemini context caching. Streamlit
reuses the Chroma client, but the inspector does not track cache hit/miss
counts. Keep these settings private.

### Saved course files

Signed-in users can save uploaded course files in a private Supabase Storage
bucket and load them again in later sessions. Guest uploads remain temporary.
The app scopes each object to the verified Google account ID and uses the
Supabase service-role key only on the server. That key bypasses Storage RLS,
so keep it only in local ignored secrets or Streamlit Cloud Secrets; never put
it in browser code or commit it.

To configure saved files:

1. Create a Supabase project and create a **private** Storage bucket named
   `slide2quiz-course-files` (or choose another bucket name).
2. Add `SUPABASE_URL`, `SUPABASE_SERVICE_ROLE_KEY`, and optionally
   `SUPABASE_STORAGE_BUCKET` to local `.streamlit/secrets.toml` or Streamlit
   Community Cloud **Settings → Secrets**. Use the project URL and server-only
   service-role key from Supabase project settings.
3. Sign into Slide2Quiz, upload a supported PDF, PowerPoint, or Word file, and
   choose **Save uploaded files to my library**. Later, open **Saved course
   files** and load a file into the current session.

   For local development, add these top-level entries to
   `.streamlit/secrets.toml`:

   ```toml
   SUPABASE_URL = "https://your-project.supabase.co"
   SUPABASE_SERVICE_ROLE_KEY = "your-server-only-service-role-key"
   SUPABASE_STORAGE_BUCKET = "slide2quiz-course-files"
   ```

   The app stores original files in Supabase Storage. When loaded, files are
   downloaded and parsed again, and the searchable Chroma index is rebuilt for
that session; embeddings and indexes are not persisted between sessions.
Users can delete their saved files from the library.

Start the app:

```bash
streamlit run app.py
```

### Streamlit Community Cloud

The live app is deployed from the repository's `main` branch using `app.py`.
Configure the Google OAuth client to allow the redirect URI
`https://slide2quiz.streamlit.app/oauth2callback`. Add the Gemini key and OIDC
settings plus the Supabase project URL and server-only Storage key in the app's
Streamlit Cloud settings under **Settings → Secrets**:

```toml
GEMINI_API_KEY = "your-google-gemini-api-key"
DEVELOPER_EMAIL = "your-google-email@example.com"
SLIDE2QUIZ_DEBUG_DETAILS = "1"
SUPABASE_URL = "https://your-project.supabase.co"
SUPABASE_SERVICE_ROLE_KEY = "your-server-only-service-role-key"
SUPABASE_STORAGE_BUCKET = "slide2quiz-course-files"

[auth]
redirect_uri = "https://slide2quiz.streamlit.app/oauth2callback"
cookie_secret = "a-different-long-random-secret"
client_id = "your-google-oauth-client-id"
client_secret = "your-google-oauth-client-secret"
server_metadata_url = "https://accounts.google.com/.well-known/openid-configuration"
```

Keep secrets out of the repository. If the Google OAuth consent screen is in
testing mode, add each permitted account as a test user. Gemini model
availability and API quotas depend on the Google AI Studio project associated
with the key.

## Run tests

From the project directory, with the virtual environment activated:

```bash
python -m unittest discover -s tests -v
```

## How it is built

- **Streamlit** provides the web interface.
- **PyPDF**, **python-pptx**, and **python-docx** extract text from supported
  course files.
- **ChromaDB** indexes extracted source units and retrieves relevant context.
- **Google Gemini API** generates structured quiz content. The app tries
  `gemini-3.5-flash-lite`, then `gemini-3.6-flash`, then `gemini-helium` only
  after transient API errors or timeouts.
- **SQLite** stores generated quizzes and study progress.
- **ReportLab** creates downloadable PDF study guides.

### Project files

| File | Purpose |
| --- | --- |
| `app.py` | Streamlit interface and application flow |
| `parser.py` | PDF, PowerPoint, and Word text extraction |
| `vector_store.py` | ChromaDB indexing and source retrieval |
| `quiz_gen.py` | Gemini prompts, generation, and quiz validation |
| `progress_store.py` | SQLite quiz history, answers, and progress |
| `exporter.py` | PDF study guide generation |
| `tests/` | Unit tests |

## Data and limitations

- Google OIDC sign-in is optional. Signed-in quiz histories, answers, and
  progress are scoped to that Google account in the local SQLite database
  `study_progress.sqlite3`. In the hosted demo, this database is local to the
  app environment and is not a guaranteed, portable backup.
- Guests can use the app without an account. Their progress uses a random
  browser-session identifier and is not attached to a Google account or
  available in later sessions. Guest rows may remain in the local SQLite
  database after the session ends.
- Existing quiz rows created before sign-in was added have no reliable owner;
  they remain stored but are hidden and are not assigned to an account.
- Uploaded-text indexes are kept in separate in-memory ChromaDB collections
  for each Streamlit session. Clearing uploads deletes that session's index;
  indexes from sessions that end without clearing remain in memory until the
  app process restarts. Quiz history and progress are separately scoped to the
  authenticated Google account.
- Uploaded course text is processed by the app and relevant retrieved content
  is sent to the Gemini API to generate questions. Do not upload confidential
  or restricted material unless you are permitted to share it with that
  service.
- The app extracts text; image-only or scanned PDFs may not provide readable
  text for quiz generation.
- Generated questions and citations should be reviewed against the original
  course material. AI-generated content can be incomplete or incorrect.
- The app is a course-project prototype, not a multi-user learning management
  system.

## Team

- Haileyesus Abebe Zewdu
- Onur Rutbil
- Matilda Afriyie
