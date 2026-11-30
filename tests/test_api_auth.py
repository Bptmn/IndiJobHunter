"""Sign-in of the API: the app's password opens a session held in a cookie, and every route but
signing in needs that session (api/auth.py, routes/session.py)."""

import shutil
import time
from datetime import UTC, datetime, timedelta
from http.cookies import SimpleCookie
from pathlib import Path
from uuid import uuid4

import pytest
from api_services import api_services
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient
from sign_in import APP_PASSWORD, PASSWORD, sign_in_headers

from indijobhunter.api import create_app
from indijobhunter.api.auth import (
    SESSION_COOKIE,
    SESSION_DAYS,
    AppPassword,
    WeakPassword,
)
from indijobhunter.api.limits import (
    EVERY_ADDRESS,
    MAX_BODY_BYTES,
    SIGN_IN_ATTEMPTS_PER_MINUTE,
    SIGN_IN_ATTEMPTS_PER_MINUTE_IN_ALL,
    network_of,
)
from indijobhunter.config.parameter_store import FileParameterStore
from indijobhunter.config.profile import Profile

ROOT = Path(__file__).parent.parent
NOW = datetime.now(UTC)


@pytest.fixture
def store(tmp_path: Path) -> FileParameterStore:
    shutil.copy(ROOT / "settings.example.yaml", tmp_path / "settings.yaml")
    shutil.copy(ROOT / "profiles" / "example.profile.yaml", tmp_path / "me.profile.yaml")
    return FileParameterStore(tmp_path / "me.profile.yaml", tmp_path / "settings.yaml")


@pytest.fixture
def client(store: FileParameterStore) -> TestClient:
    services = api_services(store)
    return TestClient(create_app(services))


def _set_cookie(response_headers: list[str]) -> SimpleCookie:
    cookie: SimpleCookie = SimpleCookie()
    for header in response_headers:
        cookie.load(header)
    return cookie


# The password and its sessions -------------------------------------------------------------------


def test_the_password_needs_fifteen_characters() -> None:
    with pytest.raises(WeakPassword):
        AppPassword.of("x" * 14)
    AppPassword.of("x" * 15)


def test_only_the_password_matches() -> None:
    assert APP_PASSWORD.matches(PASSWORD)
    assert not APP_PASSWORD.matches(PASSWORD + " ")
    assert not APP_PASSWORD.matches("")
    assert not APP_PASSWORD.matches("\ud800")  # a lone surrogate is a wrong password


def test_a_session_holds_until_its_end() -> None:
    session = APP_PASSWORD.new_session(NOW)
    assert APP_PASSWORD.session_holds(session, NOW + timedelta(days=SESSION_DAYS - 1))
    assert not APP_PASSWORD.session_holds(session, NOW + timedelta(days=SESSION_DAYS, seconds=1))


@pytest.mark.parametrize(
    "session",
    [None, "", "garbage", "123", "123.", ".signature", "²³.x", "1.é", "9" * 5000 + ".x"],
)
def test_anything_but_a_signed_session_is_refused(session: str | None) -> None:
    assert not APP_PASSWORD.session_holds(session, NOW)


def test_a_session_whose_end_was_moved_is_refused() -> None:
    ends, _, signature = APP_PASSWORD.new_session(NOW).partition(".")
    assert not APP_PASSWORD.session_holds(f"{int(ends) + 86400}.{signature}", NOW)


def test_changing_the_password_ends_every_session() -> None:
    session = APP_PASSWORD.new_session(NOW)
    assert not AppPassword.of(PASSWORD + "-changed").session_holds(session, NOW)


def test_the_password_shows_in_no_log() -> None:
    assert PASSWORD not in repr(APP_PASSWORD)
    assert "_session_key" not in repr(APP_PASSWORD)


# The API -----------------------------------------------------------------------------------------


def test_every_route_but_signing_in_needs_the_session(client: TestClient) -> None:
    routes = [route for route in client.app.routes if isinstance(route, APIRoute)]  # type: ignore[attr-defined]
    for route in routes:
        if route.path == "/session":
            continue
        path = route.path.replace("{run_id}", str(uuid4())).replace("{offer_id}", "1")
        for method in route.methods:
            response = client.request(method, path)
            assert response.status_code == 401, (method, path)
            assert response.json() == {"detail": "sign-in required"}
    other = AppPassword.of("another password of the app").new_session(NOW)
    client.cookies.set(SESSION_COOKIE, other)
    response = client.get("/profile")
    assert response.json() == {"detail": "sign-in required"}  # the same answer, whatever the reason


def test_signing_in_sets_a_cookie_the_page_cannot_read(client: TestClient) -> None:
    signed_in = client.post("/session", json={"password": PASSWORD})
    assert signed_in.status_code == 204
    [header] = signed_in.headers.get_list("set-cookie")
    cookie = _set_cookie([header])[SESSION_COOKIE]
    assert cookie["httponly"] is True
    assert cookie["samesite"] == "strict"
    assert cookie["path"] == "/"
    assert int(cookie["max-age"]) == SESSION_DAYS * 24 * 3600
    assert not cookie["secure"]  # plain HTTP: a Secure cookie would not be kept
    assert client.get("/profile").status_code == 200  # the client sends the cookie back


def test_over_https_the_cookie_travels_over_https_only(store: FileParameterStore) -> None:
    services = api_services(store)
    client = TestClient(create_app(services), base_url="https://app.example.test")
    signed_in = client.post("/session", json={"password": PASSWORD})
    assert _set_cookie(signed_in.headers.get_list("set-cookie"))[SESSION_COOKIE]["secure"] is True


def test_a_wrong_password_opens_no_session(client: TestClient) -> None:
    refused = client.post("/session", json={"password": "not the password"})
    assert refused.status_code == 401
    assert refused.json() == {"detail": "wrong password"}
    assert "set-cookie" not in refused.headers
    assert client.get("/profile").status_code == 401


def test_an_address_tries_five_sign_ins_a_minute(client: TestClient) -> None:
    for _ in range(SIGN_IN_ATTEMPTS_PER_MINUTE):
        assert client.post("/session", json={"password": "a guess"}).status_code == 401
    refused = client.post("/session", json={"password": PASSWORD})
    assert refused.status_code == 429
    assert int(refused.headers["retry-after"]) > 0
    assert "set-cookie" not in refused.headers


def test_every_address_together_tries_twenty_sign_ins_a_minute(
    store: FileParameterStore,
) -> None:
    # A caller that names a new address at each attempt (a forwarded address nginx trusts).
    app = create_app(api_services(store))
    addresses = (f"198.51.100.{n}" for n in range(1, 100))
    for _ in range(SIGN_IN_ATTEMPTS_PER_MINUTE_IN_ALL):
        guess = TestClient(app, client=(next(addresses), 50000))
        assert guess.post("/session", json={"password": "a guess"}).status_code == 401
    refused = TestClient(app, client=(next(addresses), 50000)).post(
        "/session", json={"password": PASSWORD}
    )
    assert refused.status_code == 429
    assert int(refused.headers["retry-after"]) > 0
    assert "set-cookie" not in refused.headers


def test_an_address_past_its_limit_leaves_the_others_theirs(store: FileParameterStore) -> None:
    app = create_app(api_services(store))
    eager = TestClient(app, client=("198.51.100.1", 50000))
    for _ in range(SIGN_IN_ATTEMPTS_PER_MINUTE_IN_ALL * 2):
        eager.post("/session", json={"password": "a guess"})
    other = TestClient(app, client=("198.51.100.2", 50000))
    assert other.post("/session", json={"password": PASSWORD}).status_code == 204


def test_attempts_refused_while_every_address_is_used_up_spend_none_of_the_users(
    store: FileParameterStore,
) -> None:
    app = create_app(api_services(store))
    services = app.state.services
    for _ in range(SIGN_IN_ATTEMPTS_PER_MINUTE_IN_ALL):  # others use up every address's minute
        services.sign_in_attempts_in_all.seconds_to_wait(EVERY_ADDRESS, time.monotonic())
    user = TestClient(app, client=("198.51.100.200", 50000))
    for _ in range(SIGN_IN_ATTEMPTS_PER_MINUTE * 2):
        assert user.post("/session", json={"password": PASSWORD}).status_code == 429
    assert services.sign_in_attempts.seconds_before_next("198.51.100.200", time.monotonic()) is None


def test_signing_out_removes_the_cookie(client: TestClient) -> None:
    client.post("/session", json={"password": PASSWORD})
    signed_out = client.delete("/session")
    assert signed_out.status_code == 204
    assert _set_cookie(signed_out.headers.get_list("set-cookie"))[SESSION_COOKIE].value == ""
    assert client.get("/profile").status_code == 401


def test_no_other_site_may_call_from_a_browser(client: TestClient) -> None:
    preflight = client.options(
        "/profile",
        headers={
            "Origin": "https://elsewhere.example.test",
            "Access-Control-Request-Method": "GET",
        },
    )
    assert "access-control-allow-origin" not in preflight.headers


def test_answers_carry_the_security_headers_and_no_documentation(client: TestClient) -> None:
    for response in (client.get("/profile", headers=sign_in_headers()), client.get("/profile")):
        assert response.headers["strict-transport-security"].startswith("max-age=")
        assert response.headers["x-content-type-options"] == "nosniff"
        assert response.headers["referrer-policy"] == "no-referrer"
        assert "frame-ancestors 'none'" in response.headers["content-security-policy"]
        assert response.headers["cache-control"] == "no-store"
    for path in ("/docs", "/redoc", "/openapi.json"):
        assert client.get(path, headers=sign_in_headers()).status_code == 404


def test_an_internal_error_answers_without_its_detail() -> None:
    class BrokenParameters(FileParameterStore):
        def load_profile(self) -> Profile:
            raise RuntimeError("password=hunter2 in a connection string")

    broken = BrokenParameters(
        ROOT / "profiles" / "example.profile.yaml", ROOT / "settings.example.yaml"
    )
    services = api_services(broken)
    client = TestClient(create_app(services), raise_server_exceptions=False)
    response = client.get("/profile", headers=sign_in_headers())
    assert response.status_code == 500
    assert response.text == "Internal Server Error"
    # Sent from outside the middleware, yet with every security header.
    assert response.headers["cache-control"] == "no-store"
    assert response.headers["x-content-type-options"] == "nosniff"


def test_a_hostile_password_or_session_gets_a_plain_refusal(client: TestClient) -> None:
    # JSON's own escape, which the API decodes to a lone surrogate.
    lone_surrogate = '{"password": "\\ud800"}'
    headers = {"Content-Type": "application/json"}
    refused = client.post("/session", content=lone_surrogate, headers=headers)
    assert refused.status_code == 422
    client.cookies.set(SESSION_COOKIE, "9" * 5000 + ".x")
    assert client.get("/profile").status_code == 401


def test_an_invalid_request_is_answered_without_the_values_sent(client: TestClient) -> None:
    refused = client.post("/session", json={"password": "a password far too long" * 100})
    assert refused.status_code == 422
    assert "far too long" not in refused.text
    # The shape of every invalid request and parameter: the problems field by field.
    assert refused.json()["source"] == "request"
    assert [issue["field"] for issue in refused.json()["issues"]] == ["password"]


def test_a_body_too_large_is_refused_before_it_is_read_whole(
    client: TestClient, store: FileParameterStore
) -> None:
    refused = client.post("/session", json={"password": "x" * 5_000})
    assert refused.status_code == 413
    assert refused.headers["cache-control"] == "no-store"  # inside the security headers
    # Every other body: a whole profile is a few tens of kilobytes, past MAX_BODY_BYTES is no
    # profile. Nothing is saved.
    profile = client.get("/profile", headers=sign_in_headers()).json()
    padded = {**profile, "looking_for": "x" * (MAX_BODY_BYTES + 44_000)}
    too_large = client.put("/profile", json=padded, headers=sign_in_headers())
    assert too_large.status_code == 413
    assert too_large.headers["cache-control"] == "no-store"
    assert store.load_profile().looking_for == profile["looking_for"]


@pytest.mark.parametrize(
    "from_elsewhere",
    [
        {"Sec-Fetch-Site": "same-site"},  # another subdomain, another port of localhost
        {"Sec-Fetch-Site": "cross-site"},
        {"Origin": "https://other.example.test"},
        {"Origin": "http://testserver:8080"},  # the same host, another port
    ],
)
def test_a_write_from_another_page_is_refused_even_with_the_session(
    client: TestClient, from_elsewhere: dict[str, str]
) -> None:
    client.cookies.set(SESSION_COOKIE, APP_PASSWORD.new_session(datetime.now(UTC)))
    before = client.get("/settings").json()["min_score_shown"]
    refused = client.patch("/settings", json={"min_score_shown": 80}, headers=from_elsewhere)
    assert refused.status_code == 403
    after = client.get("/settings", headers=from_elsewhere)  # a read goes through
    assert after.json()["min_score_shown"] == before != 80


def test_a_write_from_the_interfaces_own_page_goes_through(client: TestClient) -> None:
    for own_page in ({"Sec-Fetch-Site": "same-origin"}, {"Origin": "http://testserver"}):
        signed_in = client.post("/session", json={"password": PASSWORD}, headers=own_page)
        assert signed_in.status_code == 204


@pytest.mark.parametrize(
    ("address", "counted_as"),
    [
        ("203.0.113.7", "203.0.113.7"),
        ("2001:db8:1:2:aaaa::1", "2001:db8:1:2::/64"),
        ("2001:db8:1:2:bbbb::9", "2001:db8:1:2::/64"),  # the same machine's next address
        ("testclient", "testclient"),
    ],
)
def test_sign_ins_are_counted_per_address_and_per_ipv6_network(
    address: str, counted_as: str
) -> None:
    assert network_of(address) == counted_as
