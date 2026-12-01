"""IndiJobHunter: a LangGraph agent watching freelance boards and ranking missions for a profile."""

from importlib.metadata import version

# Written once, in pyproject.toml, and read from the installed package: the API serves it to the
# interface (`GET /me`), so a release moves one line.
__version__ = version("indijobhunter")
