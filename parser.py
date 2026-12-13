from pypdf import PdfReader
from pptx import Presentation
from docx import Document
from docx.table import Table
from docx.text.paragraph import Paragraph

def extract_slides(uploaded_file) -> list[dict]:
    """Extracts text slide-by-slide from an uploaded PDF file."""
    reader = PdfReader(uploaded_file)
    slides = []
    for i, page in enumerate(reader.pages):
        text = page.extract_text() or ""
        if text.strip():
            slides.append({
                "slide_number": i + 1,
                "text": text.strip()
            })
    return slides

def extract_pptx_slides(uploaded_file) -> list[dict]:
    """Extract text from each slide in an uploaded PowerPoint file."""
    presentation = Presentation(uploaded_file)
    slides = []

    for slide_number, slide in enumerate(presentation.slides, start=1):
        text = "\n".join(
            shape.text.strip()
            for shape in slide.shapes
            if shape.has_text_frame and shape.text.strip()
        )
        if text:
            slides.append({
                "slide_number": slide_number,
                "text": text,
            })

    return slides


def extract_docx_sections(uploaded_file) -> list[dict]:
    """Extract text from a Word document, grouping content under headings."""
    document = Document(uploaded_file)
    sections = []
    current_section = []

    for block in document.iter_inner_content():
        if isinstance(block, Paragraph):
            text = block.text.strip()
            if not text:
                continue
            if block.style.name.startswith("Heading ") and current_section:
                sections.append("\n".join(current_section))
                current_section = []
            current_section.append(text)
        elif isinstance(block, Table):
            rows = [
                " | ".join(cell.text.strip() for cell in row.cells)
                for row in block.rows
            ]
            table_text = "\n".join(row for row in rows if row.strip(" |"))
            if table_text:
                current_section.append(table_text)

    if current_section:
        sections.append("\n".join(current_section))

    return [
        {"slide_number": section_number, "text": text}
        for section_number, text in enumerate(sections, start=1)
    ]