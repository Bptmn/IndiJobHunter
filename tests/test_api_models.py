"""`GET /models`: OpenRouter's models a step can use and each step's default, signed in only."""

import shutil
from pathlib import Path

import httpx
from api_services import api_services
from fastapi.testclient import TestClient
from sign_in import sign_in_headers

from indijobhunter.api.app import create_app
from indijobhunter.config.parameter_store import FileParameterStore
from indijobhunter.config.settings import default_settings
from indijobhunter.llm.openrouter_catalog import CatalogModel, OpenRouterCatalog

ROOT = Path(__file__).parent.parent
LUNA = CatalogModel(
    id="openai/gpt-6-luna",
    name="OpenAI: GPT-6 Luna",
    input_price=0.1,
    output_price=0.5,
)


def _client(tmp_path: Path, catalog: OpenRouterCatalog, signed_in: bool = True) -> TestClient:
    shutil.copy(ROOT / "settings.example.yaml", tmp_path / "settings.yaml")
    shutil.copy(ROOT / "profiles" / "example.profile.yaml", tmp_path / "me.profile.yaml")
    store = FileParameterStore(tmp_path / "me.profile.yaml", tmp_path / "settings.yaml")
    services = api_services(store, model_catalog=catalog)
    return TestClient(create_app(services), headers=sign_in_headers() if signed_in else {})


def test_the_models_a_step_can_use_come_with_each_step_s_default(tmp_path: Path) -> None:
    response = _client(tmp_path, OpenRouterCatalog(lambda: [LUNA])).get("/models")
    assert response.status_code == 200
    choices = response.json()
    assert choices["models"] == [LUNA.model_dump(mode="json")]
    defaults = default_settings().models
    assert choices["defaults"]["score"] == defaults["score"].model_dump(mode="json")
    assert set(choices["defaults"]) == set(defaults)


def test_openrouter_down_answers_a_bad_gateway(tmp_path: Path) -> None:
    def down() -> list[CatalogModel]:
        raise httpx.ConnectError("down")

    response = _client(tmp_path, OpenRouterCatalog(down)).get("/models")
    assert response.status_code == 502
    assert response.json() == {"detail": "OpenRouter's list of models could not be read"}


def test_the_models_need_the_session(tmp_path: Path) -> None:
    def never() -> list[CatalogModel]:
        raise AssertionError("OpenRouter must not be read without a session")

    response = _client(tmp_path, OpenRouterCatalog(never), signed_in=False).get("/models")
    assert response.status_code == 401
