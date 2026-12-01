"""IndiJobHunter: a LangGraph agent watching freelance boards and ranking missions for a profile."""

from importlib.metadata import version

# Written once, in pyproject.toml, and read from the installed package: the API serves it to the
# interface (`GET /me`). A release moves that line, then regenerates uv.lock (`uv lock`) and the
# OpenAPI document (`uv run indijobhunter openapi`), which the checks hold to it.
__version__ = version("indijobhunter")
