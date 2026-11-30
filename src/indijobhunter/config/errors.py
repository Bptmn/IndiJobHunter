"""Configuration errors: every problem of a file is reported at once, each with its field."""

from pathlib import Path

from pydantic import BaseModel


class ConfigIssue(BaseModel):
    """One problem found in a config file, located by a dotted field path."""

    field: str
    message: str


class ConfigError(Exception):
    """A config file could not be loaded; carries every problem found in it."""

    def __init__(self, source: Path, issues: list[ConfigIssue]) -> None:
        self.source = source
        self.issues = issues
        super().__init__(str(self))

    def __str__(self) -> str:
        return "\n".join(f"{self.source.name}: {i.field} — {i.message}" for i in self.issues)
