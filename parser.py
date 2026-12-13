from pypdf import PdfReader
from pptx import Presentation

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