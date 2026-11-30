"""Limits of the API: the signed-in user has every right, within the caps the models
themselves validate (10 keywords saved, tested with the keywords' route; 5 countries), and one
address sends a bounded number of requests a minute (docs/security.md)."""

import shutil
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

import pytest
import yaml
from api_services import api_services
from fakes import ScriptedLLM
from fastapi.testclient import TestClient
from langchain_core.messages import BaseMessage
from pydantic import BaseModel
from sign_in import sign_in_headers

from indijobhunter.analysis.search_keywords import SearchKeywordsOutput
from indijobhunter.api import create_app
from indijobhunter.api.run_manager import RunManager
from indijobhunter.config.parameter_store import FileParameterStore
from indijobhunter.config.settings import available_sources, default_settings

ROOT = Path(__file__).parent.parent
GENERATE = "/profile/keywords/generate"


@pytest.fixture
def store(tmp_path: Path) -> FileParameterStore:
    """The example profile searching one country, two keywords, and settings switching codeur
    off, the other sources left at their defaults."""
    settings = yaml.safe_load((ROOT / "settings.example.yaml").read_text("utf-8"))
    settings["sources"] = {"codeur": {"enabled": False}}
    (tmp_path / "settings.yaml").write_text(yaml.safe_dump(settings), "utf-8")
    profile = yaml.safe_load((ROOT / "profiles" / "example.profile.yaml").read_text("utf-8"))
    profile["work_mode"]["countries"] = ["FR"]
    (tmp_path / "me.profile.yaml").write_text(yaml.safe_dump(profile), "utf-8")
    keywords = {"keywords": ["LLM", "RAG"]}
    (tmp_path / "me.keywords.yaml").write_text(yaml.safe_dump(keywords), "utf-8")
    return FileParameterStore(tmp_path / "me.profile.yaml", tmp_path / "settings.yaml")


def _default_sources() -> list[str]:
    """The sources the defaults switch on, in their order."""
    return available_sources(default_settings())


def _sources_on(settings: dict[str, Any]) -> list[str]:
    return [name for name, options in settings["sources"].items() if options["enabled"]]


def _client(
    store: FileParameterStore, runs: RunManager | None = None, llm: ScriptedLLM | None = None
) -> TestClient:
    services = api_services(
        store,
        runs=runs or RunManager(run_watch_pass=_run_ending_at_once),
        # Unless the test scripts one, every LLM step fails.
        build_llm=lambda settings: llm or ScriptedLLM({}),
    )
    return TestClient(create_app(services))


def _run_ending_at_once(
    parameters: Any, options: Any, *, on_run_started: Any, on_stage_progress: Any, **_: Any
) -> Any:
    on_run_started(str(uuid4()), datetime.now(UTC))
    raise RuntimeError("stopped by the test")


def _start_run_and_wait_for_its_end(client: TestClient) -> int:
    started = client.post("/runs", json={}, headers=sign_in_headers())
    if started.status_code == 202:
        while client.get("/last-run", headers=sign_in_headers()).json()["state"] == "running":
            time.sleep(0.01)
    return started.status_code


def _keywords_answer(keywords: list[str]) -> ScriptedLLM:
    def answer(schema: type[BaseModel], messages: list[BaseMessage]) -> BaseModel:
        return SearchKeywordsOutput(keywords=keywords, title_exclusions=[], rationale="test")

    return ScriptedLLM({"search_keywords": answer})


# Every right -----------------------------------------------------------------------------------


def test_the_user_runs_and_generates_keywords_as_often_as_they_ask(
    store: FileParameterStore,
) -> None:
    client = _client(store, llm=_keywords_answer(["data engineer"]))
    assert [_start_run_and_wait_for_its_end(client) for _ in range(4)] == [202] * 4
    generated = [client.post(GENERATE, headers=sign_in_headers()) for _ in range(7)]
    assert [answer.status_code for answer in generated] == [200] * 7


def test_a_profile_names_five_countries_at_most(store: FileParameterStore) -> None:
    client = _client(store)
    profile = client.get("/profile", headers=sign_in_headers()).json()
    profile["work_mode"]["countries"] = ["FR", "BE", "DE", "ES", "150"]
    assert client.put("/profile", json=profile, headers=sign_in_headers()).is_success
    profile["work_mode"]["countries"] = ["FR", "BE", "DE", "ES", "IT", "PT"]
    refused = client.put("/profile", json=profile, headers=sign_in_headers())
    assert refused.status_code == 422
    assert refused.json()["issues"][0]["field"] == "work_mode.countries"


def test_the_user_switches_on_every_source(store: FileParameterStore) -> None:
    client = _client(store)
    every_source = {name: {"enabled": True} for name in _default_sources()}
    saved = client.patch("/settings", json={"sources": every_source}, headers=sign_in_headers())
    assert saved.status_code == 200, saved.text
    assert _sources_on(saved.json()) == _default_sources()


def test_a_source_the_settings_leave_out_is_on_for_the_interface_and_the_run(
    store: FileParameterStore,
) -> None:
    searched: list[str] = []

    def recording_run(parameters: Any, options: Any, **kwargs: Any) -> Any:
        sources = parameters.settings.sources.items()
        searched.extend(sorted(name for name, settings in sources if settings["enabled"]))
        return _run_ending_at_once(parameters, options, **kwargs)

    client = _client(store, RunManager(run_watch_pass=recording_run))
    shown = client.get("/settings", headers=sign_in_headers()).json()
    # Every source of the defaults is listed; only codeur was switched off.
    assert list(shown["sources"]) == list(default_settings().sources)
    on = sorted(_sources_on(shown))
    assert on == sorted(name for name in _default_sources() if name != "codeur")
    assert _start_run_and_wait_for_its_end(client) == 202
    assert searched == on


def test_the_onboarding_starts_with_every_source_and_no_daily_run(tmp_path: Path) -> None:
    shutil.copy(ROOT / "settings.example.yaml", tmp_path / "settings.yaml")
    store = FileParameterStore(tmp_path / "me.profile.yaml", tmp_path / "settings.yaml")
    client = _client(store)
    identity = {"name": "Sam Lee", "title": "", "summary": "", "skills": ["dbt"]}
    identity["languages"] = ["en"]
    body = {"identity": identity, "countries": ["FR"], "residence_country": "FR"}
    started = client.post("/onboarding/own-profile", json=body, headers=sign_in_headers())
    assert started.status_code == 204
    settings = client.get("/settings", headers=sign_in_headers()).json()
    assert _sources_on(settings) == _default_sources()
    assert settings["daily_run_enabled"] is False


# Requests per address --------------------------------------------------------------------------


def test_requests_beyond_the_minute_limit_are_refused(store: FileParameterStore) -> None:
    services = api_services(store)
    client = TestClient(create_app(services, requests_per_minute=3))
    headers = sign_in_headers()
    assert [client.get("/profile", headers=headers).status_code for _ in range(3)] == [200] * 3
    refused = client.get("/profile", headers=headers)
    assert refused.status_code == 429
    assert 0 < int(refused.headers["retry-after"]) <= 60


def test_the_rate_limit_forgets_quiet_addresses() -> None:
    from collections import deque

    from indijobhunter.api.limits import RequestRateLimit

    window = RequestRateLimit(app=None, per_minute=10).window  # type: ignore[arg-type]
    window._seen["1.2.3.4"] = deque([0.0])
    window._seen["5.6.7.8"] = deque([100.0])
    window._forget_idle_addresses(now=120.0)
    assert list(window._seen) == ["5.6.7.8"]  # the other one was quiet for over a minute
