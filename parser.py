from pypdf import PdfReader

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
