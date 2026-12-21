"""The HTTP API, end to end with `TestClient`, signed in as one user: parameters, keywords, runs.

Runs go through the real runner and graph with fake sources, a scripted LLM and in-memory
store; their results go to a fake output, as they go to the database.
"""

import logging
import shutil
import threading
import time
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from functools import partial
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from uuid import uuid4

import pytest
import yaml
from api_services import api_services
from fakes import FakeSink, FakeSource, ScriptedLLM, realistic_llm
from fastapi.testclient import TestClient
from langchain_core.messages import BaseMessage
from langgraph.store.memory import InMemoryStore
from pydantic import BaseModel
from sign_in import sign_in_headers

from indijobhunter.analysis.criteria import SCORING_CRITERIA
from indijobhunter.analysis.search_keywords import SearchKeywordsOutput
from indijobhunter.api import ApiServices, create_app
from indijobhunter.api.data_reset import DatabaseBusyError
from indijobhunter.api.routes.runs import LastRun
from indijobhunter.api.run_manager import RunManager, RunStatus
from indijobhunter.config.keywords import load_search_keywords
from indijobhunter.config.parameter_store import FileParameterStore
from indijobhunter.config.profile import Profile
from indijobhunter.config.settings import default_settings
from indijobhunter.domain.items import RawItem, RemotePolicy, SourceFacts
from indijobhunter.domain.output import OfferEvent, QualifiedOffer, RunSummary
from indijobhunter.reporting.inbox import RunHistoryEntry, StoredRun
from indijobhunter.runner import run_watch_pass_with_parameters
from indijobhunter.sources import SOURCE_REGISTRY
from indijobhunter.sources.base import SourceError, SourceErrorKind

ROOT = Path(__file__).parent.parent
EXAMPLE_PROFILE = ROOT / "profiles" / "example.profile.yaml"
EXAMPLE_KEYWORDS = ROOT / "profiles" / "example.keywords.yaml"
EXAMPLE_SETTINGS = ROOT / "settings.example.yaml"
SECRET = "sk-or-test-secret-value"


@pytest.fixture(autouse=True)
def _api_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OPENROUTER_API_KEY", SECRET)


@pytest.fixture
def store(tmp_path: Path) -> FileParameterStore:
    """Profile `me` with its keywords, and settings writing to the temporary folder."""
    profiles_dir = tmp_path / "profiles"
    profiles_dir.mkdir()
    shutil.copy(EXAMPLE_PROFILE, profiles_dir / "me.profile.yaml")
    shutil.copy(EXAMPLE_KEYWORDS, profiles_dir / "me.keywords.yaml")
    settings = yaml.safe_load(EXAMPLE_SETTINGS.read_text("utf-8"))
    settings["output_dir"] = str(tmp_path / "output")
    settings_path = tmp_path / "settings.yaml"
    settings_path.write_text(yaml.safe_dump(settings, allow_unicode=True), "utf-8")
    return FileParameterStore(profiles_dir / "me.profile.yaml", settings_path)


def _offer(native_id: str, title: str, hours_ago: int) -> RawItem:
    return RawItem(
        source="free_work",
        native_id=native_id,
        url=f"https://www.free-work.com/fr/tech-it/job-mission/{native_id}",
        published_at=datetime.now(UTC) - timedelta(hours=hours_ago),
        title=title,
        text=f"{title}. Mission longue.",
        facts=SourceFacts(remote_policy=RemotePolicy.FULL_REMOTE, company=f"Client {native_id}"),
    )


class BlockingSource(FakeSource):
    """A source that waits for `release` before answering, to keep a run in progress."""

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.release = threading.Event()

    def fetch_offers(self, request):
        assert self.release.wait(timeout=10), "the test never released the source"
        return super().fetch_offers(request)


@pytest.fixture
def source() -> BlockingSource:
    items = [
        _offer("101", "Ingénieur IA Agents", 3),  # qualified, score 100
        _offer("102", "Développeur LLM", 2),  # qualified, score 50
        _offer("103", "Support utilisateurs", 1),  # excluded by relevance
    ]
    source = BlockingSource("free_work", items)
    source.release.set()
    return source


def _services(store: FileParameterStore, **services: Any) -> ApiServices:
    return api_services(
        store,
        **services,
    )


def _client(services: ApiServices) -> TestClient:
    return TestClient(create_app(services), headers=sign_in_headers())


@pytest.fixture
def results() -> FakeSink:
    """The user's results output, as the database is in the deployment."""
    return FakeSink()


@pytest.fixture
def services(
    store: FileParameterStore, profile: Profile, source: FakeSource, results: FakeSink
) -> ApiServices:
    run = partial(
        run_watch_pass_with_parameters,
        llm=realistic_llm(profile),
        sources=[source],
        sinks=[],
        store=InMemoryStore(),
    )
    return _services(store, runs=RunManager(run), results_sink=lambda: results)


@pytest.fixture
def client(services: ApiServices) -> TestClient:
    return _client(services)


def _finished_run(client: TestClient) -> dict[str, Any]:
    """Start a run, follow it to its end as the interface does (polling) and return its status."""
    started = client.post("/runs")
    assert started.status_code == 202, started.text
    return _wait_for_end(client, started.json()["run_id"])


def _wait_for_end(client: TestClient, run_id: str) -> dict[str, Any]:
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        status = client.get("/last-run").json()
        if status["run_id"] == run_id and status["state"] != "running":
            return status
        time.sleep(0.02)
    raise AssertionError(f"run {run_id} did not end")


def _emitted_offers(results: FakeSink) -> list[QualifiedOffer]:
    """The offers the last run sent to the results output, in its order."""
    events, _ = results.emitted[-1]
    return [event.offer for event in events if isinstance(event, OfferEvent)]


# Parameters --------------------------------------------------------------------------------


def test_the_sources_come_with_their_name_and_logo(client: TestClient) -> None:
    sources = {source["name"]: source for source in client.get("/sources").json()}
    assert set(sources) == set(SOURCE_REGISTRY)
    assert sources["free_work"]["display_name"] == "Free-Work"
    assert sources["free_work"]["logo"].startswith("data:image/svg+xml;base64,")
    assert sources["codeur"]["logo"].startswith("data:image/png;base64,")
    assert sources["collective"]["logo_on_dark"].startswith("data:image/svg+xml;base64,")
    assert sources["linkedin"]["logo_on_dark"] is None
    assert sources["himalayas"]["description"].startswith("Remote jobs only")
    # Each option the Sources page sets, with its bounds and its words.
    linkedin_options = {option["name"]: option for option in sources["linkedin"]["options"]}
    detail_pages = linkedin_options["max_detail_requests"]
    assert (detail_pages["default"], detail_pages["minimum"], detail_pages["maximum"]) == (
        200,
        0,
        1000,
    )
    assert detail_pages["label"] == "Offer pages read per run"
    assert sources["freelancermap"]["options"] == []
    # The sites of remote work only, which a profile refusing full remote leaves out.
    assert {name for name, source in sources.items() if source["remote_only"]} == {
        "upwork",
        "himalayas",
    }


def test_the_city_search_finds_a_city_as_one_types_its_name(client: TestClient) -> None:
    found = client.get("/cities", params={"query": "lyo"}).json()
    assert found[0] == {
        "id": 2996944,
        "name": "Lyon",
        "region": "Auvergne-Rhône-Alpes",
        "country": "FR",
    }
    assert client.get("/cities", params={"query": ""}).json() == []
    assert client.get("/cities", params={"query": "x" * 101}).status_code == 422
    assert client.get("/cities/2996944").json()["name"] == "Lyon"
    assert client.get("/cities/1").status_code == 404


def test_a_home_area_is_saved_with_the_profile(client: TestClient) -> None:
    profile = client.get("/profile").json()
    profile["work_mode"]["home_area"] = {"city_id": 2996944, "radius_km": 30}
    assert client.put("/profile", json=profile).status_code == 200
    assert client.get("/profile").json()["work_mode"]["home_area"] == {
        "city_id": 2996944,
        "radius_km": 30,
    }
    # A city the table no longer holds (rebuilt since) leaves the profile readable: a run refuses
    # it, saying to choose the city again (`check_profile_for_a_run`).
    profile["work_mode"]["home_area"] = {"city_id": 1, "radius_km": 30}
    assert client.put("/profile", json=profile).status_code == 200
    assert client.get("/profile").json()["work_mode"]["home_area"]["city_id"] == 1


def test_a_profile_reads_back_as_the_model(client: TestClient, profile: Profile) -> None:
    response = client.get("/profile")
    assert response.status_code == 200
    assert Profile.model_validate(response.json()) == profile


def test_the_profile_is_not_found_before_it_is_saved(
    client: TestClient, store: FileParameterStore
) -> None:
    store.profile_path.unlink()
    response = client.get("/profile")
    assert response.status_code == 404
    assert response.json() == {"detail": "no profile yet"}


def test_replacing_a_profile_writes_its_file(client: TestClient, store: FileParameterStore) -> None:
    data = client.get("/profile").json()
    data["min_daily_rate"] = 650
    response = client.put("/profile", json=data)
    assert response.status_code == 200
    assert store.load_profile().min_daily_rate == 650
    assert client.get("/profile").json()["min_daily_rate"] == 650


def test_putting_the_profile_creates_it_when_none_is_saved(
    client: TestClient, store: FileParameterStore
) -> None:
    data = client.get("/profile").json()
    store.profile_path.unlink()
    assert client.put("/profile", json=data).status_code == 200
    assert client.get("/profile").json() == data


def test_an_invalid_profile_is_refused_field_by_field(
    client: TestClient, store: FileParameterStore
) -> None:
    data = client.get("/profile").json()
    data["work_mode"]["max_onsite_day_per_week"] = 0  # typo of max_onsite_days_per_week
    data["min_daily_rate"] = -1
    response = client.put("/profile", json=data)
    assert response.status_code == 422
    body = response.json()
    assert body["source"] == "profile"
    fields = {issue["field"] for issue in body["issues"]}
    assert fields == {"work_mode.max_onsite_day_per_week", "min_daily_rate"}
    assert store.load_profile().min_daily_rate != -1  # nothing written


def test_an_invalid_profile_file_is_reported_on_read(
    client: TestClient, store: FileParameterStore
) -> None:
    store.profile_path.write_text("looking_for: agents\n", "utf-8")
    response = client.get("/profile")
    assert response.status_code == 422
    assert response.json()["source"] == "me.profile.yaml"
    assert "identity" in {issue["field"] for issue in response.json()["issues"]}


def test_keywords_read_and_replace(client: TestClient, store: FileParameterStore) -> None:
    assert client.get("/profile/keywords").json()["keywords"][0] == "intelligence artificielle"
    response = client.put("/profile/keywords", json={"keywords": [" RAG ", "LangGraph"]})
    assert response.status_code == 200
    assert response.json() == {"keywords": ["RAG", "LangGraph"]}
    assert load_search_keywords(store.keywords_path) == ["RAG", "LangGraph"]


def test_invalid_keywords_are_refused(client: TestClient) -> None:
    response = client.put("/profile/keywords", json={"keywords": ["RAG", "rag"]})
    assert response.status_code == 422
    assert response.json()["issues"] == [{"field": "keywords", "message": "'rag' is listed twice"}]


def test_more_than_ten_keywords_are_refused(client: TestClient) -> None:
    eleven = [f"keyword {n}" for n in range(11)]
    response = client.put("/profile/keywords", json={"keywords": eleven})
    assert response.status_code == 422
    [issue] = response.json()["issues"]
    assert issue["field"] == "keywords"
    assert "at most 10" in issue["message"]


def test_a_profile_without_keywords_has_none_to_read(
    client: TestClient, store: FileParameterStore
) -> None:
    store.keywords_path.unlink()
    assert client.get("/profile/keywords").status_code == 404


def test_keywords_cannot_be_saved_before_the_profile(
    client: TestClient, store: FileParameterStore
) -> None:
    store.profile_path.unlink()
    assert client.put("/profile/keywords", json={"keywords": ["RAG"]}).status_code == 404


def _keywords_llm(keywords: list[str]) -> ScriptedLLM:
    def answer(schema: type[BaseModel], messages: list[BaseMessage]) -> BaseModel:
        return SearchKeywordsOutput(
            keywords=keywords, title_exclusions=["Télévendeur", "RAG"], rationale="from the targets"
        )

    return ScriptedLLM({"search_keywords": answer})


def test_generated_keywords_are_proposed_not_saved(
    services: ApiServices, store: FileParameterStore
) -> None:
    services.build_llm = lambda settings: _keywords_llm(["agents IA", "RAG", "rag"])
    response = _client(services).post("/profile/keywords/generate")
    assert response.status_code == 200
    body = response.json()
    assert body["keywords"] == ["agents IA", "RAG"]
    assert body["title_exclusions"] == ["Télévendeur"]  # never a word of a keyword
    profile = store.load_profile()
    assert (body["looking_for"], body["avoid"]) == (profile.looking_for, profile.avoid)
    # The saved list is unchanged.
    assert store.load_search_keywords()[0] == "intelligence artificielle"


def test_the_last_proposal_is_kept_until_the_onboarding_ends(
    services: ApiServices, store: FileParameterStore
) -> None:
    client = _client(services)
    services.build_llm = lambda settings: _keywords_llm(["agents IA"])
    # Outside the onboarding, a proposal is only answered.
    assert client.post("/profile/keywords/generate").status_code == 200
    assert client.get("/profile/keywords/proposal").json() is None
    store.save_onboarding_step("keywords")
    proposed = client.post("/profile/keywords/generate").json()
    # A reload reads it again, with no new call.
    services.build_llm = lambda settings: ScriptedLLM({})
    assert client.get("/profile/keywords/proposal").json() == proposed
    assert client.put("/onboarding", json={"step": None}).status_code == 200
    assert client.get("/profile/keywords/proposal").json() is None
    # One that lands once the onboarding ended is not kept either.
    services.build_llm = lambda settings: _keywords_llm(["agents IA"])
    assert client.post("/profile/keywords/generate").status_code == 200
    assert client.get("/profile/keywords/proposal").json() is None


def test_a_failed_generation_is_a_bad_gateway(services: ApiServices) -> None:
    services.build_llm = lambda settings: ScriptedLLM({})  # every step fails
    response = _client(services).post("/profile/keywords/generate")
    assert response.status_code == 502
    # A fixed text: the error the client wraps may quote the provider or the model's output.
    assert response.json() == {
        "detail": "the LLM step search_keywords failed (cost $0.0000)",
        "account_refusal": None,
    }


def test_generation_without_api_key_names_the_variable(
    store: FileParameterStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("OPENROUTER_API_KEY")
    response = _client(_services(store)).post("/profile/keywords/generate")
    assert response.status_code == 422
    assert response.json()["issues"][0]["field"] == "OPENROUTER_API_KEY"


@pytest.fixture
def defaults_store(store: FileParameterStore, tmp_path: Path) -> FileParameterStore:
    """Profile `me` on the defaults of the settings alone, as the API's database starts."""
    settings_path = tmp_path / "defaults.settings.yaml"
    settings_path.write_text("", "utf-8")
    return FileParameterStore(store.profile_path, settings_path)


def _stored_settings(store: FileParameterStore) -> Any:
    return yaml.safe_load(store.settings_path.read_text("utf-8"))


def test_the_settings_are_served_as_they_apply(
    client: TestClient, store: FileParameterStore
) -> None:
    response = client.get("/settings")
    assert response.status_code == 200
    served = response.json()
    assert served == store.load_settings().model_dump(mode="json")
    assert served["sources"]["linkedin"]["enabled"] is True
    assert served["models"]["score"]["model"] == "deepseek/deepseek-v4.1-flash"
    assert (served["min_score_shown"], served["archive_after_days"]) == (50, 15)
    assert (served["daily_run_enabled"], served["daily_run_time"]) == (False, "07:00:00")
    assert SECRET not in response.text


def test_saved_settings_keep_only_what_differs_from_the_defaults(
    defaults_store: FileParameterStore,
) -> None:
    client = _client(_services(defaults_store))
    changes = {
        "sources": {"linkedin": {"enabled": False}},
        "min_score_shown": 55,
        "daily_run_time": "06:30",
    }
    response = client.patch("/settings", json=changes)
    assert response.status_code == 200, response.text
    assert response.json() == client.get("/settings").json()
    assert response.json()["daily_run_time"] == "06:30:00"
    assert _stored_settings(defaults_store) == {
        "sources": {"linkedin": {"enabled": False}},
        "min_score_shown": 55,
        "daily_run_time": "06:30:00",
    }
    run_settings = defaults_store.load_run_parameters().settings
    assert run_settings.sources["linkedin"]["enabled"] is False
    assert run_settings.sources["linkedin"] == {"enabled": False}  # its options, its module's


def test_a_change_keeps_the_other_settings_and_a_default_chosen_again_follows_the_code(
    defaults_store: FileParameterStore,
) -> None:
    client = _client(_services(defaults_store))
    assert client.patch("/settings", json={"archive_after_days": 3}).status_code == 200
    response = client.patch("/settings", json={"min_score_shown": 60})
    assert response.status_code == 200, response.text
    assert response.json()["archive_after_days"] == 3
    assert client.patch("/settings", json={"archive_after_days": 15}).status_code == 200
    assert _stored_settings(defaults_store) == {"min_score_shown": 60}


def test_the_daily_run_switches_on_outside_a_demo(defaults_store: FileParameterStore) -> None:
    client = _client(_services(defaults_store))
    response = client.patch("/settings", json={"daily_run_enabled": True})
    assert response.status_code == 200, response.text
    assert response.json()["daily_run_enabled"] is True
    assert defaults_store.load_settings().daily_run_enabled is True


def test_a_source_s_option_set_back_to_its_module_s_default_is_no_longer_stored(
    defaults_store: FileParameterStore,
) -> None:
    client = _client(_services(defaults_store))
    detail_pages = {"sources": {"linkedin": {"max_detail_requests": 100}}}
    assert client.patch("/settings", json=detail_pages).status_code == 200
    assert _stored_settings(defaults_store) == detail_pages
    back = {"sources": {"linkedin": {"max_detail_requests": 200}}}  # LinkedIn's own default
    assert client.patch("/settings", json=back).status_code == 200
    assert _stored_settings(defaults_store) == {}  # a later default of the module applies


def test_a_step_s_model_chosen_anew_comes_with_its_own_description(
    defaults_store: FileParameterStore,
) -> None:
    client = _client(_services(defaults_store))
    response = client.patch("/settings", json={"models": {"score": {"model": "some/model"}}})
    assert response.status_code == 200, response.text
    score = response.json()["models"]["score"]
    # Not the default model's output format; its fallback stays the default one.
    assert (score["model"], score["structured_output"]) == ("some/model", "function_calling")
    assert (
        score["fallback"] == default_settings().models["score"].model_dump(mode="json")["fallback"]
    )
    assert _stored_settings(defaults_store)["models"]["score"]["model"] == "some/model"


def test_the_interface_has_no_language_to_choose(client: TestClient) -> None:
    # English only: neither a setting nor a route keeps a language.
    assert "language" not in client.get("/me").json()
    assert client.patch("/settings", json={"language": "fr"}).status_code == 422
    assert client.put("/me/language", json={"language": "fr"}).status_code in {404, 405}


def test_the_time_zone_is_an_iana_name_kept_with_the_settings(client: TestClient) -> None:
    assert client.get("/me").json()["time_zone"] is None  # the interface saves the browser's
    saved = client.patch("/settings", json={"time_zone": "America/New_York"})
    assert saved.status_code == 200 and saved.json()["time_zone"] == "America/New_York"
    assert client.get("/me").json()["time_zone"] == "America/New_York"
    # The older names browsers still report, which some systems' databases leave out (tzdata).
    for older in ["Asia/Calcutta", "Europe/Kiev"]:
        assert client.patch("/settings", json={"time_zone": older}).status_code == 200, older
    for unknown in ["Paris", "CET+1", "../../etc/passwd", "Europe/Atlantis"]:
        refused = client.patch("/settings", json={"time_zone": unknown})
        assert refused.status_code == 422, unknown
        assert [issue["field"] for issue in refused.json()["issues"]] == ["time_zone"]


def test_settings_a_run_would_refuse_are_refused_with_their_field(
    client: TestClient, store: FileParameterStore
) -> None:
    before = store.settings_path.read_text("utf-8")
    sources = {"make_community": {"enabled": True}, "free_work": {"max_page": 3}}
    response = client.patch("/settings", json={"sources": sources, "min_score_shown": 60})
    assert response.status_code == 422
    issues = {issue["field"]: issue["message"] for issue in response.json()["issues"]}
    assert set(issues) == {"sources.make_community", "sources.free_work.max_page"}
    assert issues["sources.make_community"].startswith("unknown source (known: ")
    models = {"draft": {"model": "some/model"}}
    response = client.patch("/settings", json={"min_score_shown": 101, "models": models})
    assert response.status_code == 422
    fields = {issue["field"] for issue in response.json()["issues"]}
    assert fields == {"min_score_shown", "models.draft"}
    # A source the code does not know is refused even switched off: a typo would leave it read.
    typo = client.patch("/settings", json={"sources": {"linkedln": {"enabled": False}}})
    assert typo.status_code == 422
    assert [issue["field"] for issue in typo.json()["issues"]] == ["sources.linkedln"]
    assert store.settings_path.read_text("utf-8") == before  # nothing saved


# Runs --------------------------------------------------------------------------------------


def test_a_run_reports_its_stages_then_its_summary(client: TestClient) -> None:
    status = _finished_run(client)
    assert status["state"] == "completed"
    assert status["summary"]["offers_by_status"]["qualified"] == 2
    assert status["stage"] == "emit_and_commit"  # the last step that started
    stages = {stage["node"]: stage for stage in status["stages"]}
    assert status["stages"][0]["node"] == "summarize_triage"
    assert status["stages"][-1]["node"] == "emit_and_commit"
    # One branch per new offer, all started before the first one finished.
    assert stages["rate_relevance"]["started"] == stages["rate_relevance"]["finished"] == 3
    assert stages["collect_offers"]["counts"]["raw_items"] == 3
    # Each source's share of the collection: done, with the offers it read.
    collected = stages["collect_offers"]["sources"]
    assert collected and all(source["state"] == "done" for source in collected)
    assert sum(source["count"] for source in collected) == 3
    # Every offer the relevance filter rated is finished or kept; qualification finishes the rest.
    assert sum(stages["qualify_offer"]["offers_by_status"].values()) == 2
    # Each step has its times once every branch finished.
    assert all(stage["started_at"] <= stage["finished_at"] for stage in status["stages"])


def test_a_run_reads_the_last_day_unless_started_to_read_further_back(
    store: FileParameterStore, profile: Profile, source: BlockingSource
) -> None:
    """With nothing read yet, a source reads the last day; the onboarding's first run asks for the
    days the user chose, a week at most."""
    for body, days in ((None, 1), ({"lookback_days": 7}, 7)):
        run = partial(
            run_watch_pass_with_parameters,
            llm=realistic_llm(profile),
            sources=[source],
            sinks=[],
            store=InMemoryStore(),  # nothing read yet
        )
        client = _client(_services(store, runs=RunManager(run)))
        source.fetch_calls.clear()
        started = client.post("/runs", json=body)
        assert started.status_code == 202, started.text
        status = _wait_for_end(client, started.json()["run_id"])
        assert status["state"] == "completed"
        since = datetime.fromisoformat(status["started_at"]) - timedelta(days=days)
        assert source.fetch_calls == [since]

    for refused in (0, 8):
        answer = client.post("/runs", json={"lookback_days": refused})
        assert answer.status_code == 422
        assert [issue["field"] for issue in answer.json()["issues"]] == ["lookback_days"]


def test_only_a_run_still_going_can_be_stopped(client: TestClient) -> None:
    status = _finished_run(client)
    assert client.post(f"/runs/{status['run_id']}/stop").status_code == 409  # already over
    assert client.post(f"/runs/{uuid4()}/stop").status_code == 404


def test_a_run_writes_its_steps_to_the_logs(
    client: TestClient, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.INFO, logger="indijobhunter.api.run_log"):
        status = _finished_run(client)
    lines = [record.getMessage() for record in caplog.records if record.name.endswith("run_log")]
    prefix = f"run {status['run_id']}: "
    assert all(line.startswith(prefix) for line in lines)
    lines = [line.removeprefix(prefix) for line in lines]
    assert lines[0] == "started"
    # The offers' steps show as the step they run inside, with what each offer's way gave.
    analysed = [line for line in lines if line.startswith("analyse_offer ")]
    assert analysed[:3] == [
        "analyse_offer started",
        "analyse_offer 1/3 done",
        "analyse_offer 2/3 done",
    ]
    assert analysed[3].startswith("analyse_offer finished in ")
    assert analysed[3].endswith(": relevant 2, to_qualify 2, results 3")
    assert not any(line.startswith(("rate_relevance", "qualify_offer")) for line in lines)
    assert lines[-1].startswith("completed in ")
    assert "2 qualified" in lines[-1]


def test_an_unknown_run_is_not_found(client: TestClient) -> None:
    run_id = "0b7e4c1a-5d3f-4e2b-9a61-7c8d2f1e3b45"
    assert client.post(f"/runs/{run_id}/stop").status_code == 404
    assert client.post("/runs/not-a-uuid/stop").status_code == 422


def test_the_last_run_is_the_one_this_process_ran(client: TestClient) -> None:
    assert client.get("/last-run").json() is None
    run_id = _finished_run(client)["run_id"]
    last = client.get("/last-run").json()
    assert (last["run_id"], last["state"]) == (run_id, "completed")
    assert last["summary"]["offers_by_status"]["qualified"] == 2


def test_the_last_run_keeps_its_steps_once_it_is_stored(services: ApiServices) -> None:
    """The stored copy of a run starts with its trace, a little after the process's record: the
    record, which alone holds the steps, is the one served for a run the process knows."""
    client = _client(services)
    status = _finished_run(client)
    later = datetime.fromisoformat(status["started_at"]) + timedelta(seconds=2)
    stored = StoredRun(
        run_id=status["run_id"],
        state="completed",
        started_at=later,
        finished_at=later,
        summary=RunSummary.model_validate(status["summary"]),
    )
    services.inbox = SimpleNamespace(latest_run=lambda: stored)  # type: ignore[assignment]
    last = client.get("/last-run").json()
    assert last["run_id"] == status["run_id"]
    assert last["stages"] == status["stages"] != []


def test_a_stored_run_no_process_runs_shows_as_interrupted(services: ApiServices) -> None:
    """Recorded as going, unknown to the process: the API could not take it up at its start, so
    its user can start another."""
    now = datetime.now(UTC)
    stored = StoredRun(
        run_id="019a0000-0000-7000-8000-0000000000b1",
        state="running",
        started_at=now,
        finished_at=None,
        summary=None,
    )
    services.inbox = SimpleNamespace(latest_run=lambda: stored)  # type: ignore[assignment]
    last = _client(services).get("/last-run").json()
    assert (last["run_id"], last["state"]) == (stored.run_id, "interrupted")


def test_a_run_going_stays_the_last_run_though_a_skipped_day_is_recorded_after_it(
    services: ApiServices, source: BlockingSource
) -> None:
    """ "Run now" at 06:58, the daily run due at 07:00 is skipped and recorded after it started:
    the banner keeps following the run going, then shows it once it ends after the skipped day."""
    client = _client(services)
    source.release.clear()
    run_id = client.post("/runs", json={}).json()["run_id"]
    skipped_at = datetime.now(UTC) + timedelta(seconds=1)
    skipped = StoredRun(
        run_id="019a0000-0000-7000-8000-0000000000c1",
        state="skipped",
        started_at=skipped_at,
        finished_at=skipped_at,
        summary=None,
        error="skipped: a run is in progress",
    )
    services.inbox = SimpleNamespace(latest_run=lambda: skipped)  # type: ignore[assignment]
    last = client.get("/last-run").json()
    assert (last["run_id"], last["state"]) == (run_id, "running")

    time.sleep(1.1)  # the run ends after the skipped day was recorded
    source.release.set()
    assert _wait_for_end(client, run_id)["state"] == "completed"
    assert client.get("/last-run").json()["run_id"] == run_id


def test_the_last_run_carries_every_field_of_a_run_status() -> None:
    # `GET /last-run` builds it from a run's status, and Pydantic drops a key it does not know:
    # a field added to the status must be added to the banner's model too.
    assert RunStatus.model_fields.keys() <= LastRun.model_fields.keys()


def test_a_second_run_is_refused_while_one_goes(client: TestClient, source: BlockingSource) -> None:
    source.release.clear()
    first = client.post("/runs", json={})
    assert first.status_code == 202
    run_id = first.json()["run_id"]
    assert client.get("/last-run").json()["state"] == "running"

    second = client.post("/runs", json={})
    assert second.status_code == 409
    assert run_id in second.json()["detail"]

    source.release.set()
    assert _wait_for_end(client, run_id)["state"] == "completed"
    assert client.post("/runs", json={}).status_code == 202  # free again


def test_starting_again_deletes_the_data_and_forgets_the_runs(services: ApiServices) -> None:
    deleted: list[str] = []
    services.delete_all_data = lambda: deleted.append("everything")
    client = _client(services)
    _finished_run(client)

    answer = client.delete("/data")

    assert answer.status_code == 204, answer.text
    assert deleted == ["everything"]
    assert client.get("/last-run").json() is None  # the banner shows no run of before


def test_starting_again_is_refused_while_a_run_goes(
    services: ApiServices, source: BlockingSource
) -> None:
    deleted: list[str] = []
    services.delete_all_data = lambda: deleted.append("everything")
    client = _client(services)
    source.release.clear()
    run_id = client.post("/runs", json={}).json()["run_id"]

    refused = client.delete("/data")

    assert refused.status_code == 409
    assert run_id in refused.json()["detail"]
    assert deleted == []
    source.release.set()
    assert _wait_for_end(client, run_id)["state"] == "completed"


def test_deleting_offers_is_refused_while_a_run_goes(
    services: ApiServices, source: BlockingSource
) -> None:
    # The results database of these tests reaches nothing: the refusal comes before it.
    client = _client(services)
    source.release.clear()
    run_id = client.post("/runs", json={}).json()["run_id"]

    refused = client.delete("/stored-offers", params={"tab": "to_review"})

    assert refused.status_code == 409
    assert run_id in refused.json()["detail"]
    source.release.set()
    assert _wait_for_end(client, run_id)["state"] == "completed"


def test_starting_again_on_a_busy_database_deletes_nothing_and_says_so(
    services: ApiServices,
) -> None:
    def busy() -> None:
        raise DatabaseBusyError

    services.delete_all_data = busy
    client = _client(services)
    status = _finished_run(client)

    answer = client.delete("/data")

    assert answer.status_code == 503
    assert "nothing was deleted" in answer.json()["detail"]
    assert client.get("/last-run").json()["run_id"] == status["run_id"]  # nothing forgotten


def test_a_failed_run_reports_its_error(
    store: FileParameterStore, profile: Profile, source: FakeSource
) -> None:
    run = partial(
        run_watch_pass_with_parameters,
        llm=realistic_llm(profile),
        sources=[source],
        sinks=[FakeSink(fail=True)],
        store=InMemoryStore(),
    )
    failed = _finished_run(_client(_services(store, runs=RunManager(run))))
    assert failed["state"] == "failed"
    assert failed["summary"] is None
    # The output is named; its cause, which may name a database host, stays in the logs.
    assert failed["error"] == "the output 'fake' failed (the API's logs tell why)"


# Results -----------------------------------------------------------------------------------


def test_the_results_go_to_the_user_output_best_score_first(
    client: TestClient, results: FakeSink
) -> None:
    run_id = _finished_run(client)["run_id"]
    offers = _emitted_offers(results)
    assert [(o.title, o.status, o.score.score if o.score else None) for o in offers] == [
        ("Ingénieur IA Agents", "qualified", 100),
        ("Développeur LLM", "qualified", 50),
        ("Support utilisateurs", "excluded", None),
    ]
    best = offers[0]
    assert best.run_id == run_id
    assert best.extracted is not None
    assert best.extracted.work_mode.remote_policy == "full_remote"
    assert best.score is not None
    assert [c.criterion_id for c in best.score.criteria] == [c.id for c in SCORING_CRITERIA]
    assert offers[2].excluded_at == "relevance"


# Application -------------------------------------------------------------------------------


def test_openapi_documents_every_route(services: ApiServices) -> None:
    paths = set(create_app(services).openapi()["paths"])
    assert paths == {
        "/profile",
        "/profile/keywords",
        "/profile/keywords/generate",
        "/profile/keywords/proposal",
        "/identity/from-linkedin-pdf",
        "/settings",
        "/onboarding/own-profile",
        "/onboarding",
        "/runs",
        "/runs/{run_id}/stop",
        "/runs/{run_id}/rerun",
        "/last-run",
        "/offers",
        "/offers/{offer_id}",
        "/offers/{offer_id}/opened",
        "/offers/{offer_id}/tracking",
        "/offers/{offer_id}/archived",
        "/offers/{offer_id}/application-draft",
        "/offers/{offer_id}/cv",
        "/offers/{offer_id}/cv.pdf",
        "/offers/{offer_id}/cv.png",
        "/stored-offers",
        "/run-history",
        "/me",
        "/data",
        "/sources",
        "/models",
        "/cities",
        "/cities/{city_id}",
        "/session",
    }


@pytest.fixture(autouse=True)
def _no_stray_threads() -> Iterator[None]:
    """A test must not leave a run thread behind (it would write after the folder is gone)."""
    yield
    for thread in threading.enumerate():
        if thread.name.startswith("run:"):
            thread.join(timeout=10)


# Without memory, new parameters --------------------------------------------------------------


def _client_running(
    parameters: FileParameterStore, profile: Profile, results: FakeSink, **dependencies: Any
) -> TestClient:
    run = partial(run_watch_pass_with_parameters, llm=realistic_llm(profile), **dependencies)
    return _client(_services(parameters, runs=RunManager(run), results_sink=lambda: results))


def test_a_profile_minimum_budget_round_trips(client: TestClient) -> None:
    data = client.get("/profile").json()
    data["min_project_budget"] = 5000
    assert client.put("/profile", json=data).status_code == 200
    assert client.get("/profile").json()["min_project_budget"] == 5000
    data["min_project_budget"] = 0
    response = client.put("/profile", json=data)
    assert response.status_code == 422
    assert response.json()["issues"][0]["field"] == "min_project_budget"


def test_an_offer_under_the_minimum_budget_is_excluded_at_budget(
    store: FileParameterStore, profile: Profile
) -> None:
    budgeted = _offer("201", "Ingénieur IA Agents", 2)
    budgeted.facts = budgeted.facts.model_copy(update={"budget_min": 500, "budget_max": 1500})
    results = FakeSink()
    client = _client_running(
        store,
        profile,
        results,
        sources=[FakeSource("free_work", [budgeted])],
        sinks=[],
        store=InMemoryStore(),
    )
    data = client.get("/profile").json()
    data["min_project_budget"] = 2000
    client.put("/profile", json=data)

    _finished_run(client)
    offers = _emitted_offers(results)
    assert [(offer.status, offer.excluded_at) for offer in offers] == [("excluded", "budget")]


def test_only_the_latest_runs_are_kept_in_the_process(services: ApiServices) -> None:
    services.runs = RunManager(services.runs._run_watch_pass, max_kept_runs=1)
    client = _client(services)
    first = _finished_run(client)["run_id"]
    second = _finished_run(client)["run_id"]
    assert services.runs.find_run(first) is None
    assert services.runs.find_run(second) is not None


# Running a run's failed sources again -------------------------------------------------------


class StoredRuns(SimpleNamespace):
    """The runs stored, as the database keeps them: the latest run and its history."""

    def __init__(self) -> None:
        super().__init__(stored=None)

    def latest_run(self) -> StoredRun | None:
        return self.stored

    def latest_ran_run(self) -> StoredRun | None:
        return self.stored

    def list_run_history(self, limit: int) -> list[Any]:
        if self.stored is None:
            return []
        return [RunHistoryEntry(**self.stored.model_dump(), trigger="manual", cost_usd=None)]


def test_a_failed_source_runs_again_and_completes_its_run(
    store: FileParameterStore, profile: Profile
) -> None:
    """Collective fails, Free-Work reads its offers; Collective back, the run of it again reads
    only it, under the first run's id, and that run's row gets what it found."""
    free_work = FakeSource("free_work", [_offer("101", "Ingénieur IA Agents", 3)])
    collective = FakeSource(
        "collective", error=SourceError(SourceErrorKind.ACCESS_DENIED, "refused")
    )
    memory = InMemoryStore()

    def run(parameters: Any, options: Any, **callbacks: Any) -> Any:
        sources = [
            source
            for source in (free_work, collective)
            if not options.only_sources or source.name in options.only_sources
        ]
        return run_watch_pass_with_parameters(
            parameters,
            options,
            llm=realistic_llm(profile),
            sources=sources,
            sinks=[],
            store=memory,
            **callbacks,
        )

    stored = StoredRuns()
    services = _services(store, runs=RunManager(run), inbox=stored)
    client = _client(services)
    first = _finished_run(client)
    assert first["summary"]["failed_sources"] == ["collective"]
    # The banner and the history offer it once the run is stored as the latest that ran.
    stored.stored = StoredRun(
        **{k: first[k] for k in ("run_id", "state", "started_at")},
        finished_at=first["finished_at"],
        summary=RunSummary.model_validate(first["summary"]),
    )
    assert client.get("/last-run").json()["sources_to_run_again"] == ["collective"]
    (row,) = client.get("/run-history").json()
    assert row["sources_to_run_again"] == ["collective"]

    collective.error = None
    collective.items = [
        _offer("201", "Développeur LLM", 2).model_copy(update={"source": "collective"})
    ]
    free_work.fetch_calls.clear()
    started = client.post(f"/runs/{first['run_id']}/rerun")
    assert started.status_code == 202, started.text
    assert started.json()["run_id"] == first["run_id"]
    assert started.json()["rerun_sources"] == ["collective"]
    status = _wait_for_end(client, first["run_id"])

    assert free_work.fetch_calls == []  # only the failed source is read again
    assert (status["state"], status["started_at"]) == ("completed", first["started_at"])
    summary = status["summary"]
    assert summary["failed_sources"] == []
    assert summary["items_by_source"] == {"free_work": 1, "collective": 1}
    assert summary["offers_by_status"]["qualified"] == 2
    (rerun,) = summary["reruns"]
    assert (rerun["sources"], rerun["outcome"], rerun["qualified"]) == (
        ["collective"],
        "completed",
        1,
    )


def _stored_run_with_a_failed_source(run_id: str, ended_at: datetime) -> StoredRun:
    """A completed run stored as the latest that ran, Collective failed in it."""
    summary = RunSummary.model_validate(
        {
            "run_id": run_id,
            "profile_key": "me",
            "started_at": ended_at,
            "finished_at": ended_at,
            "dry_run": False,
            "items_by_source": {"collective": 0},
            "qualified_by_source": {},
            "search_keywords": [],
            "keywords_by_source": {},
            "offers_by_status": {},
            "merged_count": 0,
            "already_seen_count": 0,
            "stopped_by_step": {},
            "failed_sources": ["collective"],
            "cost_by_step": {},
            "total_cost_usd": 0.0,
            "triage_learning": {"outcome": "too_few", "decisions": 0, "patterns": 0},
        }
    )
    return StoredRun(
        run_id=run_id,
        state="completed",
        started_at=ended_at,
        finished_at=ended_at,
        summary=summary,
    )


def test_a_run_s_failed_sources_run_again_only_when_it_is_the_latest_and_none_goes(
    store: FileParameterStore, source: BlockingSource, services: ApiServices
) -> None:
    stored = StoredRuns()
    services.inbox = stored  # type: ignore[assignment]
    client = _client(services)
    run_id = "019b0000-0000-7000-8000-0000000000a1"
    assert client.post(f"/runs/{run_id}/rerun").status_code == 409  # no run yet
    stored.stored = _stored_run_with_a_failed_source(run_id, datetime.now(UTC))
    assert client.post(f"/runs/{uuid4()}/rerun").status_code == 409  # not the latest
    # While a run goes, none is offered, and none starts.
    source.release.clear()
    going = client.post("/runs", json={}).json()["run_id"]
    (row,) = client.get("/run-history").json()
    assert row["sources_to_run_again"] == []
    assert client.post(f"/runs/{run_id}/rerun").status_code == 409
    source.release.set()
    _wait_for_end(client, going)


def test_a_run_s_failed_sources_run_again_only_on_the_day_it_ended(
    services: ApiServices,
) -> None:
    """The next run reads them from where they failed, and an offer a rerun found days later
    would be dated by the run's end: neither new nor kept out of the archive."""
    stored = StoredRuns()
    services.inbox = stored  # type: ignore[assignment]
    client = _client(services)
    run_id = "019b0000-0000-7000-8000-0000000000a2"
    stored.stored = _stored_run_with_a_failed_source(run_id, datetime.now(UTC) - timedelta(days=2))
    assert client.get("/last-run").json()["sources_to_run_again"] == []
    (row,) = client.get("/run-history").json()
    assert row["sources_to_run_again"] == []
    assert client.post(f"/runs/{run_id}/rerun").status_code == 409
