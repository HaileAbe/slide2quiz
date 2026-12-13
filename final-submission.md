# Slide2Quiz — Final Project Submission

## Team members

- Haileyesus Abebe Zewdu
- Onur Rutbil
- Matilda Afriyie

## Video presentation

https://drive.google.com/file/d/1ectTkShE5-LkvF2HHF7XpCaBy5YqLRBy/view?usp=sharing

## Project repository

https://github.com/HaileAbe/slide2quiz

## Live app

https://slide2quiz.streamlit.app

## Project report

### 1. User and Problem Statement

Slide2Quiz helps university students prepare for dense, slide-heavy exams.
Creating practice quizzes manually is time-consuming, passive rereading can
create a false sense of readiness, and generic chatbots may produce
off-syllabus answers without showing their source. Students need a practical
way to test their understanding against course materials.

### 2. Research Summary

The project focuses on students who use lecture slides to prepare for
technical exams. Student feedback identified a need to work with more than
PowerPoint files; this informed the addition of PDF and Word document support.

### 3. Prototype or Experiment

We built a live Streamlit prototype at
[slide2quiz.streamlit.app](https://slide2quiz.streamlit.app). It accepts PDF,
PowerPoint, and Word files, retrieves relevant course text, and generates
multiple-choice quizzes with slide or section citations. Practice Quiz gives
immediate feedback; Exam Simulation saves draft answers and reports results
after submission; Scenario Lab practises applying concepts to hypothetical
situations. Quizzes include difficulty labels and a separate Boss Battle.
Study Progress History supports saved quizzes and resumable attempts, while
the Misconception Museum reviews missed answers. Students can download a PDF
study guide.

### 4. Test Findings

Students asked for broader file-format support. The prototype began with
PowerPoint files, so PDF and Word (`.docx`) support were added. This is the
documented product change based on student feedback; no formal tester count
or verbatim quotes are available.

### 5. One-Page Pitch

Slide2Quiz turns course materials into cited practice questions so students
can spend less time making quizzes and more time checking their understanding.
All 38 automated tests pass, covering parsing, quiz structure and citations,
retrieval metadata, and progress storage. These tests verify software
behaviour, not the factual accuracy or learning impact of generated quizzes.
The repository's `eval.py` can measure format validity, citation validity,
and word overlap with cited PDF slides, but no representative quiz-evaluation
results are reported here; word overlap alone cannot prove correctness. The
text-based prototype may miss information in image- or diagram-heavy slides,
so generated answers should be checked against the source.

### 6. Next-Step Recommendation

Run a structured exam-preparation pilot with classmates using varied course
materials. Observe usability, manually check question accuracy and citations,
and include image- and diagram-heavy slides. This would test whether the app
helps students find knowledge gaps and show whether visual-content support
should be the next technical improvement.
