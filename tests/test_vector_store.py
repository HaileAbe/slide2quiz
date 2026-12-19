import unittest

from vector_store import (
    delete_chroma_collection,
    get_chroma_collection,
    index_slides,
    search_slides,
)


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
    def test_session_collections_keep_indexing_and_deletion_isolated(self) -> None:
        class IndexCollection:
            def __init__(self) -> None:
                self.documents = {}

            def get(self) -> dict:
                return {"ids": list(self.documents)}

            def delete(self, ids: list[str]) -> None:
                for document_id in ids:
                    del self.documents[document_id]

            def add(self, documents: list[str], ids: list[str], **kwargs) -> None:
                self.documents.update(zip(ids, documents))

        class Client:
            def __init__(self) -> None:
                self.collections = {}

            def get_or_create_collection(self, name: str) -> IndexCollection:
                return self.collections.setdefault(name, IndexCollection())

            def delete_collection(self, name: str) -> None:
                del self.collections[name]

        client = Client()
        first_session = get_chroma_collection(client, "first")
        second_session = get_chroma_collection(client, "second")

        index_slides(first_session, [{"slide_number": 1, "text": "First"}])
        index_slides(second_session, [{"slide_number": 1, "text": "Second"}])

        self.assertEqual(list(first_session.documents.values()), ["First"])
        self.assertEqual(list(second_session.documents.values()), ["Second"])

        delete_chroma_collection(client, "first")

        self.assertNotIn("lecture_first", client.collections)
        self.assertEqual(list(second_session.documents.values()), ["Second"])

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
