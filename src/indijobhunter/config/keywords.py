"""Search keywords of a profile: a file next to the profile, written by the user or generated.

`profiles/me.profile.yaml` is searched with the keywords of `profiles/me.keywords.yaml`. The
file is the user's to edit: `indijobhunter keywords --generate` only proposes a first list
(one LLM call), and a run never changes it.
"""

from datetime import UTC, datetime
from pathlib import Path

import yaml
from pydantic import Field, field_validator

from indijobhunter.config.base import StrictModel
from indijobhunter.config.loader import load_yaml_model

PROFILE_SUFFIX = ".profile.yaml"
KEYWORDS_SUFFIX = ".keywords.yaml"
KEYWORDS_PROPOSAL_SUFFIX = ".keywords-proposal.yaml"
MAX_KEYWORD_CHARS = 40
# Each keyword is one search per source that takes keywords (and per place on LinkedIn), in every
# run: the most a file holds and the interface saves, as the searches make most of a run's time
# and cost (docs/models-and-costs.md, "Costs").
MAX_KEYWORDS = 10


class SearchKeywordsList(StrictModel):
    """The search keywords, as a keywords file holds them and the interface saves them: the
    searches sources that take keywords run, in order."""

    keywords: list[str] = Field(min_length=1, max_length=MAX_KEYWORDS)

    @field_validator("keywords")
    @classmethod
    def _keywords_clean_and_distinct(cls, keywords: list[str]) -> list[str]:
        cleaned: list[str] = []
        for keyword in keywords:
            stripped = keyword.strip()
            if not stripped:
                raise ValueError("a keyword is blank")
            if len(stripped) > MAX_KEYWORD_CHARS:
                raise ValueError(f"{stripped!r} is longer than {MAX_KEYWORD_CHARS} characters")
            if stripped.casefold() in (k.casefold() for k in cleaned):
                raise ValueError(f"{stripped!r} is listed twice")
            cleaned.append(stripped)
        return cleaned


class KeywordsProposal(StrictModel):
    """The keywords and title words the AI last proposed for the profile, kept with it until the
    onboarding ends or a new proposal replaces them: the user adds those they want, one by one."""

    keywords: list[str]
    title_exclusions: list[str] = Field(
        description="New words that would set an offer aside by its title, for the profile's "
        "`title_exclusions`; none it already has, none that matches a keyword, a skill, the "
        "profile's title or what the profile looks for."
    )
    looking_for: str = Field(
        description="What the profile looked for when they were proposed: the onboarding asks "
        "again only once it changed."
    )
    avoid: str = Field(description="What the profile avoided when they were proposed.")


def keywords_path_for(profile_path: Path) -> Path:
    """The keywords file of a profile: `x.profile.yaml` -> `x.keywords.yaml`, same folder."""
    name = profile_path.name
    stem = name.removesuffix(PROFILE_SUFFIX) if name.endswith(PROFILE_SUFFIX) else profile_path.stem
    return profile_path.with_name(stem + KEYWORDS_SUFFIX)


def load_search_keywords(path: Path) -> list[str]:
    """The keywords of `path`; a missing, empty or invalid file raises `ConfigError`."""
    return load_yaml_model(path, SearchKeywordsList).keywords


GENERATED_BY_CLI = "generated on {date} by `indijobhunter keywords --generate`"
SAVED_BY_API = "saved on {date} from the API"


def write_search_keywords(
    path: Path, keywords: list[str], profile_key: str, origin: str = GENERATED_BY_CLI
) -> None:
    """Write a keywords file the user can then edit (a validated list, with a short header).

    `origin` completes the header's first line, with `{date}` replaced by today's date.
    """
    content = SearchKeywordsList(keywords=keywords)
    header = (
        f"# Search keywords of profile '{profile_key}', "
        f"{origin.format(date=f'{datetime.now(UTC):%Y-%m-%d}')}.\n"
        "# Edit them freely: each keyword is its own search (all its words are required)\n"
        "# and the next runs use this list as it is.\n"
    )
    body = yaml.safe_dump(content.model_dump(), allow_unicode=True, sort_keys=False)
    path.write_text(header + body, encoding="utf-8")
