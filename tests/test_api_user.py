"""The user route: the signed-in user's language of the interface and time zone, the app's
version, written once in pyproject.toml, and whether the instance is a demo."""

import tomllib
from pathlib import Path

from api_services import api_services
from fastapi.testclient import TestClient
from sign_in import sign_in_headers

from indijobhunter import __version__
from indijobhunter.api import create_app
from indijobhunter.config.parameter_store import FileParameterStore

ROOT = Path(__file__).parent.parent


def test_the_interface_learns_who_is_signed_in_and_nothing_else() -> None:
    services = api_services(
        FileParameterStore(ROOT, ROOT / "settings.example.yaml"),
    )
    me = TestClient(create_app(services)).get("/me", headers=sign_in_headers())
    assert me.json() == {
        "language": None,
        "time_zone": None,
        "version": __version__,
        "demo": False,
    }


def test_the_version_is_pyproject_s_the_one_place_a_release_moves() -> None:
    """The package, the OpenAPI document and the menu (through `GET /me`) all read it."""
    written = tomllib.loads((ROOT / "pyproject.toml").read_text("utf-8"))["project"]["version"]
    assert __version__ == written, "the installed package is stale: run `uv sync`"
