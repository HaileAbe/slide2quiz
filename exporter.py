from html import escape
from io import BytesIO
from string import ascii_uppercase

from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import (
    PageBreak,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
)


def create_study_guide_pdf(deck: dict) -> bytes:
    """Build a printable quiz PDF with a separate answer key and slide references."""
    questions = deck.get("questions")
    if not isinstance(questions, list) or not questions:
        raise ValueError("The quiz deck must contain at least one question.")

    buffer = BytesIO()
    document = SimpleDocTemplate(
        buffer,
        pagesize=A4,
        rightMargin=20 * mm,
        leftMargin=20 * mm,
        topMargin=20 * mm,
        bottomMargin=20 * mm,
        title="Practice Quiz Study Guide",
        author="Lecture-Grounded Exam Prep Agent",
    )

    styles = getSampleStyleSheet()
    styles.add(
        ParagraphStyle(
            name="GuideTitle",
            parent=styles["Title"],
            alignment=TA_CENTER,
            textColor=colors.HexColor("#17365D"),
            spaceAfter=8 * mm,
        )
    )
    styles.add(
        ParagraphStyle(
            name="QuestionHeading",
            parent=styles["Heading2"],
            textColor=colors.HexColor("#17365D"),
            spaceBefore=5 * mm,
            spaceAfter=2 * mm,
        )
    )
    styles.add(
        ParagraphStyle(
            name="Option",
            parent=styles["BodyText"],
            leftIndent=6 * mm,
            spaceAfter=1.5 * mm,
        )
    )
    styles.add(
        ParagraphStyle(
            name="Reference",
            parent=styles["BodyText"],
            textColor=colors.HexColor("#555555"),
            spaceBefore=1 * mm,
        )
    )

    def paragraph_text(value: object) -> str:
        return escape(str(value)).replace("\n", "<br/>")

    story = [
        Paragraph("Practice Quiz Study Guide", styles["GuideTitle"]),
        Paragraph(
            f"{len(questions)} questions | Answer key and slide references included",
            styles["BodyText"],
        ),
        Spacer(1, 5 * mm),
    ]

    for index, question in enumerate(questions, start=1):
        if not isinstance(question, dict):
            raise ValueError(f"Question {index} is not a valid question object.")

        story.append(
            Paragraph(
                f"Question {index} "
                f"({paragraph_text(question.get('difficulty', 'N/A'))}): "
                f"{paragraph_text(question.get('question', ''))}",
                styles["QuestionHeading"],
            )
        )
        options = question.get("options", [])
        if not isinstance(options, list):
            raise ValueError(f"Question {index} options must be a list.")
        for option_index, option in enumerate(options):
            label = (
                ascii_uppercase[option_index]
                if option_index < len(ascii_uppercase)
                else str(option_index + 1)
            )
            story.append(
                Paragraph(
                    f"{label}. {paragraph_text(option)}",
                    styles["Option"],
                )
            )
        story.append(
            Paragraph(
                f"Source: Slide {paragraph_text(question.get('slide_number', 'N/A'))}",
                styles["Reference"],
            )
        )

    story.extend(
        [
            PageBreak(),
            Paragraph("Answer Key", styles["GuideTitle"]),
        ]
    )
    for index, question in enumerate(questions, start=1):
        story.append(
            Paragraph(f"Question {index}", styles["QuestionHeading"])
        )
        story.append(
            Paragraph(
                f"<b>Correct answer:</b> "
                f"{paragraph_text(question.get('correct_answer', 'Not provided'))}",
                styles["BodyText"],
            )
        )
        story.append(Spacer(1, 2 * mm))
        story.append(
            Paragraph(
                f"<b>Explanation:</b> "
                f"{paragraph_text(question.get('explanation', 'Not provided'))}",
                styles["BodyText"],
            )
        )
        story.append(
            Paragraph(
                f"Source: Slide {paragraph_text(question.get('slide_number', 'N/A'))}",
                styles["Reference"],
            )
        )
        story.append(Spacer(1, 3 * mm))

    def add_page_number(canvas, _document):
        canvas.saveState()
        canvas.setFont("Helvetica", 9)
        canvas.setFillColor(colors.HexColor("#666666"))
        canvas.drawRightString(
            A4[0] - 20 * mm,
            12 * mm,
            f"Page {canvas.getPageNumber()}",
        )
        canvas.restoreState()

    document.build(story, onFirstPage=add_page_number, onLaterPages=add_page_number)
    return buffer.getvalue()