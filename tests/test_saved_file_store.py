import unittest
from types import SimpleNamespace
from unittest.mock import patch

from saved_file_store import (
    SavedFile,
    _headers,
    _require_owned_path,
    delete_saved_files,
    download_saved_file,
    list_saved_files,
    upload_saved_file,
)


class SavedFileStoreTests(unittest.TestCase):
    def test_service_key_is_used_only_as_storage_request_auth(self) -> None:
        self.assertEqual(
            _headers("server-secret"),
            {
                "apikey": "server-secret",
                "Authorization": "Bearer server-secret",
                "Authorization": "Bearer server-secret",
            },
        )

    def test_lists_only_file_entries_under_account_prefix(self) -> None:
        response = SimpleNamespace(
            json=lambda: [
                {
                    "name": "a" * 32 + "_Lecture_1.pdf",
                    "metadata": {"size": 123},
                    "updated_at": "2026-01-01T00:00:00Z",
                },
                {"name": "folder", "metadata": None},
                {
                    "name": "notes.txt",
                    "metadata": {"size": 20},
                },
            ],
            raise_for_status=lambda: None,
        )

        with patch("saved_file_store.httpx.post", return_value=response) as post:
            files = list_saved_files(
                "https://example.supabase.co/",
                "service-key",
                "course-files",
                "google-user-id",
            )

        self.assertEqual(
            files,
            [
                SavedFile(
                    path=f"google-user-id/{'a' * 32}_Lecture_1.pdf",
                    name="Lecture_1.pdf",
                    size=123,
                    updated_at="2026-01-01T00:00:00Z",
                )
            ],
        )
        self.assertEqual(
            post.call_args.args[0],
            "https://example.supabase.co/storage/v1/object/list/course-files",
        )
        self.assertEqual(
            post.call_args.kwargs["json"]["prefix"],
            "google-user-id/",
        )

    def test_upload_uses_private_owner_scoped_object_path(self) -> None:
        response = SimpleNamespace(raise_for_status=lambda: None)

        with patch("saved_file_store.httpx.post", return_value=response) as post:
            saved_file = upload_saved_file(
                "https://example.supabase.co",
                "service-key",
                "course-files",
                "google-user-id",
                "Lecture 1.pdf",
                b"pdf bytes",
            )

        self.assertTrue(saved_file.path.startswith("google-user-id/"))
        self.assertTrue(saved_file.path.endswith("_Lecture_1.pdf"))
        self.assertEqual(saved_file.size, len(b"pdf bytes"))
        self.assertEqual(post.call_args.kwargs["content"], b"pdf bytes")
        self.assertEqual(post.call_args.kwargs["headers"]["x-upsert"], "false")

    def test_download_and_delete_reject_paths_owned_by_other_accounts(self) -> None:
        foreign_path = "another-user/" + "a" * 32 + "_notes.pdf"

        with self.assertRaisesRegex(ValueError, "does not belong"):
            _require_owned_path("google-user-id", foreign_path)

        with (
            patch("saved_file_store.httpx.get") as get,
            self.assertRaisesRegex(ValueError, "does not belong"),
        ):
            download_saved_file(
                "https://example.supabase.co",
                "service-key",
                "course-files",
                "google-user-id",
                foreign_path,
            )
        get.assert_not_called()

        with (
            patch("saved_file_store.httpx.delete") as delete,
            self.assertRaisesRegex(ValueError, "does not belong"),
        ):
            delete_saved_files(
                "https://example.supabase.co",
                "service-key",
                "course-files",
                "google-user-id",
                [foreign_path],
            )
        delete.assert_not_called()

    def test_download_and_delete_use_storage_api(self) -> None:
        object_path = f"google-user-id/{'b' * 32}_slides.pptx"
        get_response = SimpleNamespace(
            content=b"pptx bytes",
            raise_for_status=lambda: None,
        )
        delete_response = SimpleNamespace(raise_for_status=lambda: None)

        with (
            patch("saved_file_store.httpx.get", return_value=get_response) as get,
            patch(
                "saved_file_store.httpx.delete",
                return_value=delete_response,
            ) as delete,
        ):
            content = download_saved_file(
                "https://example.supabase.co",
                "service-key",
                "course-files",
                "google-user-id",
                object_path,
            )
            delete_saved_files(
                "https://example.supabase.co",
                "service-key",
                "course-files",
                "google-user-id",
                [object_path],
            )

        self.assertEqual(content, b"pptx bytes")
        self.assertIn(object_path, get.call_args.args[0])
        self.assertEqual(
            delete.call_args.kwargs["json"],
            {"prefixes": [object_path]},
        )

    def test_rejects_unsupported_uploads_and_invalid_owner_ids(self) -> None:
        with self.assertRaisesRegex(ValueError, "Only PDF"):
            upload_saved_file(
                "https://example.supabase.co",
                "service-key",
                "course-files",
                "google-user-id",
                "malware.exe",
                b"bytes",
            )

        with self.assertRaisesRegex(ValueError, "Invalid account identifier"):
            list_saved_files(
                "https://example.supabase.co",
                "service-key",
                "course-files",
                "../another-user",
            )


if __name__ == "__main__":
    unittest.main()
