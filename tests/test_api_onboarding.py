"""The onboarding routes: the user starts from a profile of their own, and the step they are on."""

import shutil
from pathlib import Path

import pytest
from api_services import api_services
from fastapi.testclient import TestClient
from sign_in import sign_in_headers

from indijobhunter.api import create_app
from indijobhunter.config.parameter_store import FileParameterStore
from indijobhunter.domain.items import ContractType, RemotePolicy

ROOT = Path(__file__).parent.parent
HEADERS = sign_in_headers()


@pytest.fixture
def store(tmp_path: Path) -> FileParameterStore:
    shutil.copy(ROOT / "settings.example.yaml", tmp_path / "settings.yaml")
    return FileParameterStore(tmp_path / "me.profile.yaml", tmp_path / "settings.yaml")


@pytest.fixture
def client(store: FileParameterStore) -> TestClient:
    services = api_services(store)
    return TestClient(create_app(services))


def test_an_own_profile_leaves_the_settings_as_they_are(
    client: TestClient, store: FileParameterStore
) -> None:
    settings = store.settings_path.read_text("utf-8")
    body = {
        "identity": {
            "name": "Sam Lee",
            "title": "",
            "summary": "",
            "skills": ["dbt"],
            "languages": ["en"],
        },
        "countries": ["FR"],
        "residence_country": "FR",
    }
    assert client.post("/onboarding/own-profile", json=body, headers=HEADERS).status_code == 204
    # A run spends the owner's model credit, so they switch the daily run on themselves.
    assert store.settings_path.read_text("utf-8") == settings
    assert store.load_settings().daily_run_enabled is False


def test_an_own_profile_takes_the_users_identity_and_countries_on_the_defaults(
    client: TestClient, store: FileParameterStore
) -> None:
    body = {
        "identity": {
            "name": "Sam Lee",
            "title": "Data Engineer",
            "summary": "Builds data pipelines.",
            "skills": ["Python", "dbt"],
            "languages": ["en"],
        },
        "countries": ["BE", "fr"],
        "residence_country": "Belgium",
    }
    started = client.post("/onboarding/own-profile", json=body, headers=HEADERS)
    assert started.status_code == 204, started.text
    profile = store.load_profile()
    assert profile.identity.title == "Data Engineer"
    assert profile.looking_for == ""  # said next, on the Search criteria page
    assert profile.contract_types == [ContractType.FREELANCE]
    assert profile.title_exclusions == []
    # Full remote alone: hybrid would ask for the home city before the user chose it.
    assert profile.work_mode.accepted == [RemotePolicy.FULL_REMOTE]
    assert profile.work_mode.countries == ["BE", "FR"]
    assert profile.work_mode.residence_country == "BE"
    assert store.load_search_keywords() is None


def test_an_own_profile_keeps_what_the_linkedin_import_guessed_the_user_wants(
    client: TestClient, store: FileParameterStore
) -> None:
    identity = {
        "name": "Sam Lee",
        "title": "",
        "summary": "",
        "skills": ["dbt"],
        "languages": ["en"],
    }
    body = {
        "identity": identity,
        "countries": ["FR"],
        "residence_country": "FR",
        "looking_for": "- Data platform builds\n- Warehouse migrations ",
        "avoid": "- Reporting only",
    }
    started = client.post("/onboarding/own-profile", json=body, headers=HEADERS)
    assert started.status_code == 204, started.text
    profile = store.load_profile()
    assert profile.looking_for == "- Data platform builds\n- Warehouse migrations"
    assert profile.avoid == "- Reporting only"


def test_an_own_profile_reports_each_missing_field(client: TestClient) -> None:
    identity = {"name": "Sam Lee", "title": "", "summary": "", "skills": []}
    body = {"identity": identity, "countries": ["FR"], "residence_country": "FR"}
    refused = client.post("/onboarding/own-profile", json=body, headers=HEADERS)
    assert refused.status_code == 422
    fields = {issue["field"] for issue in refused.json()["issues"]}
    assert {"identity.skills", "identity.languages"} <= fields


@pytest.mark.parametrize(
    ("countries", "residence", "field"),
    [
        ([], "FR", "work_mode.countries"),
        (["Atlantis"], "FR", "work_mode.countries"),
        (["FR"], "150", "work_mode.residence_country"),  # a region is no residence
    ],
)
def test_an_own_profile_says_where_it_searches_and_where_the_user_lives(
    client: TestClient, countries: list[str], residence: str, field: str
) -> None:
    identity = {
        "name": "Sam Lee",
        "title": "",
        "summary": "",
        "skills": ["dbt"],
        "languages": ["en"],
    }
    body = {"identity": identity, "countries": countries, "residence_country": residence}
    refused = client.post("/onboarding/own-profile", json=body, headers=HEADERS)
    assert refused.status_code == 422
    assert [issue["field"] for issue in refused.json()["issues"]] == [field]


def test_a_profile_once_saved_is_kept(client: TestClient, store: FileParameterStore) -> None:
    identity = {
        "name": "Sam Lee",
        "title": "",
        "summary": "",
        "skills": ["dbt"],
        "languages": ["en"],
    }
    body = {"identity": identity, "countries": ["FR"], "residence_country": "FR"}
    assert client.post("/onboarding/own-profile", json=body, headers=HEADERS).status_code == 204
    other = {**body, "identity": {**identity, "name": "Alex Martin"}}
    again = client.post("/onboarding/own-profile", json=other, headers=HEADERS)
    assert again.status_code == 409
    assert store.load_profile().identity.name == "Sam Lee"


def _start(client: TestClient) -> None:
    identity = {"name": "Sam Lee", "skills": ["dbt"], "languages": ["en"]}
    identity |= {"title": "", "summary": ""}
    body = {"identity": identity, "countries": ["FR"], "residence_country": "FR"}
    assert client.post("/onboarding/own-profile", json=body, headers=HEADERS).status_code == 204


def test_the_onboarding_keeps_the_step_the_user_is_on_until_it_ends(client: TestClient) -> None:
    def step() -> object:
        return client.get("/onboarding", headers=HEADERS).json()["step"]

    assert step() == "profile"  # no profile yet: its first step
    _start(client)
    assert step() == "criteria"
    for next_step in ("keywords", "sources", "criteria", "first_run"):
        kept = client.put("/onboarding", json={"step": next_step}, headers=HEADERS)
        assert kept.status_code == 200
        assert step() == next_step
    assert client.put("/onboarding", json={"step": None}, headers=HEADERS).status_code == 200
    assert step() is None


def test_a_profile_saved_before_steps_were_kept_has_finished_its_onboarding(
    client: TestClient, store: FileParameterStore
) -> None:
    shutil.copy(ROOT / "profiles" / "example.profile.yaml", store.profile_path)
    assert client.get("/onboarding", headers=HEADERS).json() == {"step": None}


def test_a_step_needs_the_profile_and_a_known_name(client: TestClient) -> None:
    assert client.put("/onboarding", json={"step": "keywords"}, headers=HEADERS).status_code == 404
    _start(client)
    refused = client.put("/onboarding", json={"step": "inbox"}, headers=HEADERS)
    assert refused.status_code == 422


def test_a_demo_keeps_no_step(store: FileParameterStore) -> None:
    shutil.copy(ROOT / "profiles" / "example.profile.yaml", store.profile_path)
    client = TestClient(create_app(api_services(store, demo=True)))
    assert client.put("/onboarding", json={"step": "criteria"}).status_code == 403
    assert client.get("/onboarding").json() == {"step": None}
