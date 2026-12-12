import unittest

from vector_store import search_slides


class FakeCollection:
    def __init__(self) -> None:
        self.query_arguments = None

    def query(self, **kwargs) -> dict:
        self.query_arguments = kwargs
        return {
            "documents": [["Relevant slide text"]],
            "metadatas": [[{"slide_number": 7}]],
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


if __name__ == "__main__":
    unittest.main()
