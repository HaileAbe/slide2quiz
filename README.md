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
quiz.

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

Start the app:

```bash
streamlit run app.py
```

### Streamlit Community Cloud

The live app is deployed from the repository's `main` branch using `app.py`.
Add the key in the app's Streamlit Cloud settings under **Settings → Secrets**:

```toml
GEMINI_API_KEY = "your-google-gemini-api-key"
```

Keep secrets out of the repository. Gemini model availability and API quotas
depend on the Google AI Studio project associated with the key.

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
- **Google Gemini API** generates structured quiz content. The configured
  primary model is `gemini-3.5-flash-lite`; `gemini-3.6-flash` is tried as a
  fallback after transient API errors or timeouts.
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

- Quiz history and progress are stored in a local SQLite database named
  `study_progress.sqlite3`. In the hosted demo, this is local to the app
  environment; it is not a user account or a guaranteed, portable backup.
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
