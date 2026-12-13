import unittest

from vector_store import index_slides, search_slides


class FakeCollection:
    def __init__(self) -> None:
        self.query_arguments = None

    def query(self, **kwargs) -> dict:
        self.query_arguments = kwargs
        return {
            "documents": [["Relevant slide text"]],
            "metadatas": [[{"slide_number": 7, "source_label": "Slide"}]],
        }


class SearchSlidesTests(unittest.TestCase):
    def test_retrieval_scales_with_quiz_size(self) -> None:
        collection = FakeCollection()

        context = search_slides(collection, "agents", 30, num_questions=12)

        self.assertEqual(collection.query_arguments["n_results"], 12)
        self.assertIn("--- Slide 7 ---", context)
        self.assertIn("Relevant slide text", context)

    def test_retrieval_does_not_request_more_than_available_slides(self) -> None:
        collection = FakeCollection()

        search_slides(collection, "", 6, num_questions=20)

        self.assertEqual(collection.query_arguments["n_results"], 6)

    def test_retrieval_uses_document_section_citations(self) -> None:
        collection = FakeCollection()
        collection.query = lambda **kwargs: {
            "documents": [["Relevant document section"]],
            "metadatas": [[{"slide_number": 2, "source_label": "Section"}]],
        }

        context = search_slides(
            collection,
            "topic",
            3,
            num_questions=5,
            source_label="Section",
        )

        self.assertIn("--- Section 2 ---", context)
        self.assertIn("Relevant document section", context)

    def test_indexing_preserves_file_identity_and_unique_ids(self) -> None:
        class IndexCollection:
            def __init__(self) -> None:
                self.added = None

            def get(self) -> dict:
                return {"ids": []}

            def add(self, **kwargs) -> None:
                self.added = kwargs

        collection = IndexCollection()

        index_slides(
            collection,
            [
                {
                    "slide_number": 1,
                    "text": "First file",
                    "source_file": "lecture-a.pdf",
                    "source_label": "Slide",
                },
                {
                    "slide_number": 1,
                    "text": "Second file",
                    "source_file": "lecture-b.pdf",
                    "source_label": "Slide",
                },
            ],
        )

        self.assertEqual(collection.added["ids"], ["slide_0", "slide_1"])
        self.assertEqual(
            [meta["source_file"] for meta in collection.added["metadatas"]],
            ["lecture-a.pdf", "lecture-b.pdf"],
        )

    def test_retrieval_includes_source_filename(self) -> None:
        collection = FakeCollection()
        collection.query = lambda **kwargs: {
            "documents": [["Relevant slide text"]],
            "metadatas": [[
                {
                    "slide_number": 2,
                    "source_label": "Slide",
                    "source_file": "lecture-a.pdf",
                }
            ]],
        }

        context = search_slides(collection, "topic", 2, num_questions=5)

        self.assertIn(
            "--- Slide 2 | source_file: lecture-a.pdf ---",
            context,
        )


if __name__ == "__main__":
    unittest.main()
