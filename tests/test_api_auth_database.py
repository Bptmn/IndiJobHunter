"""Sign-in end to end against the test database: the app's password opens a session, and the
parameters are read and written in the database. Skipped without a test database
(docs/database.md).
"""

import psycopg
import pytest
from api_services import api_services
from fastapi.testclient import TestClient
from sign_in import PASSWORD

from indijobhunter.api import create_app
from indijobhunter.config.postgres_parameter_store import PostgresParameterStore

pytestmark = pytest.mark.database


def test_the_apps_password_signs_in_to_the_parameters(database_url: str) -> None:
    services = api_services(PostgresParameterStore(database_url))
    client = TestClient(create_app(services))
    assert client.get("/profile").status_code == 401

    assert client.post("/session", json={"password": PASSWORD}).status_code == 204
    saved = client.patch("/settings", json={"min_score_shown": 60})
    assert saved.status_code == 200, saved.text
    assert client.get("/settings").json() == saved.json()
    assert saved.json()["min_score_shown"] == 60
    assert saved.json()["sinks"] == []  # the API adds its database's output itself
    with psycopg.connect(database_url) as connection:
        stored = connection.execute("select overrides from app.settings").fetchone()
    assert stored == ({"min_score_shown": 60},)  # only what differs from the defaults
    assert client.get("/profile").status_code == 404  # before the onboarding
