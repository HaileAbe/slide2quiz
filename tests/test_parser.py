import unittest
from io import BytesIO

from docx import Document

from parser import extract_docx_sections


class ExtractDocxSectionsTests(unittest.TestCase):
    def test_groups_word_content_under_headings_and_includes_tables(self) -> None:
        document = Document()
        document.add_heading("Project Scope", level=1)
        document.add_paragraph("Define the project deliverables.")
        table = document.add_table(rows=1, cols=2)
        table.cell(0, 0).text = "Work package"
        table.cell(0, 1).text = "Owner"
        document.add_heading("Risk Planning", level=1)
        document.add_paragraph("Assess probability and impact.")

        uploaded_file = BytesIO()
        document.save(uploaded_file)
        uploaded_file.seek(0)

        sections = extract_docx_sections(uploaded_file)

        self.assertEqual([section["slide_number"] for section in sections], [1, 2])
        self.assertIn("Project Scope", sections[0]["text"])
        self.assertIn("Define the project deliverables.", sections[0]["text"])
        self.assertIn("Work package | Owner", sections[0]["text"])
        self.assertIn("Risk Planning", sections[1]["text"])

    def test_groups_unheaded_word_document_into_one_section(self) -> None:
        document = Document()
        document.add_paragraph("First paragraph.")
        document.add_paragraph("Second paragraph.")
        uploaded_file = BytesIO()
        document.save(uploaded_file)
        uploaded_file.seek(0)

        sections = extract_docx_sections(uploaded_file)

        self.assertEqual(
            sections,
            [{"slide_number": 1, "text": "First paragraph.\nSecond paragraph."}],
        )


if __name__ == "__main__":
    unittest.main()
