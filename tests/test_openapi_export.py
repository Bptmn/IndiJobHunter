"""The OpenAPI schema the web interface generates its types from stays in step with the API."""

from pathlib import Path

from typer.testing import CliRunner

from indijobhunter.cli import app

ROOT = Path(__file__).parent.parent
COMMITTED = ROOT / "web" / "src" / "api" / "openapi.json"


def test_the_committed_openapi_schema_is_the_api_s(tmp_path: Path) -> None:
    out = tmp_path / "openapi.json"
    result = CliRunner().invoke(app, ["openapi", "--out", str(out)])
    assert result.exit_code == 0, result.output
    assert out.read_text("utf-8") == COMMITTED.read_text("utf-8"), (
        "the API changed: run `uv run indijobhunter openapi` then `npm run api:types` in web/"
    )
