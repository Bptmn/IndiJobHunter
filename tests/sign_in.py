"""Signing in to the API in tests: the app's password made for the tests, and its session."""

from datetime import UTC, datetime

from indijobhunter.api.auth import SESSION_COOKIE, AppPassword

PASSWORD = "a-password-made-for-the-tests"
APP_PASSWORD = AppPassword.of(PASSWORD)  # drawn once: its key takes a few tenths of a second


def sign_in_headers() -> dict[str, str]:
    """The `Cookie` header of a session of the tests' password, opened now."""
    return {"Cookie": f"{SESSION_COOKIE}={APP_PASSWORD.new_session(datetime.now(UTC))}"}
