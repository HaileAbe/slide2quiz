import unittest
from types import SimpleNamespace

from app_auth import is_authorized_developer


class DeveloperAuthorizationTests(unittest.TestCase):
    def test_allows_matching_verified_signed_in_email(self) -> None:
        user = SimpleNamespace(
            is_logged_in=True,
            email="Owner@Example.com",
            email_verified=True,
        )

        self.assertTrue(
            is_authorized_developer(user, "owner@example.com")
        )

    def test_denies_nonmatching_email(self) -> None:
        user = SimpleNamespace(
            is_logged_in=True,
            email="other@example.com",
            email_verified=True,
        )

        self.assertFalse(is_authorized_developer(user, "owner@example.com"))

    def test_denies_unverified_or_signed_out_user(self) -> None:
        unverified_user = SimpleNamespace(
            is_logged_in=True,
            email="owner@example.com",
            email_verified=False,
        )
        signed_out_user = SimpleNamespace(
            is_logged_in=False,
            email="owner@example.com",
            email_verified=True,
        )

        self.assertFalse(
            is_authorized_developer(unverified_user, "owner@example.com")
        )
        self.assertFalse(
            is_authorized_developer(signed_out_user, "owner@example.com")
        )

    def test_denies_missing_or_empty_allowlist(self) -> None:
        user = SimpleNamespace(
            is_logged_in=True,
            email="owner@example.com",
            email_verified=True,
        )

        self.assertFalse(is_authorized_developer(user, None))
        self.assertFalse(is_authorized_developer(user, " "))


if __name__ == "__main__":
    unittest.main()
