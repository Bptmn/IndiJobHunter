"""Who may call the API: whoever knows the app's password, kept signed in by a session cookie.

The app has one user, the person who installed it. They choose its password in `.env`
(`INDIJOBHUNTER_APP_PASSWORD`, `MINIMUM_PASSWORD_LENGTH` characters at least), and the API does not
start without it. Signing in with it gives a session of `SESSION_DAYS` days, held in a cookie the
page's scripts cannot read and that no request another site starts carries (routes/session.py;
api/same_origin.py keeps another page of the same site from writing with it).

Nothing about sessions is stored: a session is its end date, signed with a key drawn from the
password. Changing the password therefore ends every session, in every browser, at its next
request; signing out removes the cookie of one browser.
"""

import base64
import hashlib
import hmac
from dataclasses import dataclass, field
from datetime import datetime, timedelta

SESSION_COOKIE = "indijobhunter_session"
SESSION_DAYS = 30
MINIMUM_PASSWORD_LENGTH = 15
# A session's end, in seconds since 1970: twelve digits reach the year 33658, and a longer number
# is no session (refused before Python would read it, past 4,300 digits).
_MAX_END_DIGITS = 12
# The session key is drawn from the password with scrypt, slow on purpose, so a stolen cookie does
# not let anyone test passwords fast against its signature: OWASP's minimum cost (N=2^17, r=8, p=1:
# about 128 MB and a few tenths of a second, once at start; `maxmem` lets OpenSSL take that memory,
# its default stopping at 32 MB). Changing the cost changes the key, which ends every session.
# The salt only keeps this key apart from any other use of the password.
_SESSION_KEY_SALT = b"indijobhunter session key"


class WeakPassword(ValueError):
    """The app's password is missing or shorter than `MINIMUM_PASSWORD_LENGTH` characters."""


@dataclass(frozen=True)
class AppPassword:
    """The app's password: it checks a sign-in, and signs and checks the sessions it opens.

    Holds only digests of the password, never the password itself, and keeps them out of its
    `repr`, so a log of the services shows none of it.
    """

    _password_digest: bytes = field(repr=False)
    _session_key: bytes = field(repr=False)

    @classmethod
    def of(cls, password: str) -> "AppPassword":
        if len(password) < MINIMUM_PASSWORD_LENGTH:
            raise WeakPassword(
                f"the app's password needs {MINIMUM_PASSWORD_LENGTH} characters at least"
            )
        secret = password.encode()
        return cls(
            hashlib.sha256(secret).digest(),
            hashlib.scrypt(
                secret, salt=_SESSION_KEY_SALT, n=2**17, r=8, p=1, maxmem=2**28, dklen=32
            ),
        )

    def matches(self, attempt: str) -> bool:
        """Whether `attempt` is the password. Digests of one length, compared in constant time:
        how long the answer takes says nothing of the password."""
        # "surrogatepass": a lone surrogate a client sends is a wrong password, not an error.
        typed = attempt.encode("utf-8", "surrogatepass")
        return hmac.compare_digest(hashlib.sha256(typed).digest(), self._password_digest)

    def new_session(self, now: datetime) -> str:
        """The cookie's value of a session opened at `now`: its end, and its signature."""
        ends = int((now + timedelta(days=SESSION_DAYS)).timestamp())
        return f"{ends}.{self._signature(ends)}"

    def session_holds(self, session: str | None, now: datetime) -> bool:
        """Whether a cookie's value is a session this password signed, not yet ended at `now`."""
        ends, _, signature = (session or "").partition(".")
        if not (ends.isascii() and ends.isdigit() and len(ends) <= _MAX_END_DIGITS):
            return False
        expected = self._signature(int(ends))
        signed = hmac.compare_digest(signature.encode(), expected.encode())
        return signed and now.timestamp() < int(ends)

    def _signature(self, ends: int) -> str:
        mac = hmac.new(self._session_key, f"session until {ends}".encode(), hashlib.sha256)
        return base64.urlsafe_b64encode(mac.digest()).rstrip(b"=").decode()
