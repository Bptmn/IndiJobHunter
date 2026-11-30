"""The sources of the deployment as the interface shows them: name, logo, a short description, and
each option the Sources page sets, with its bounds, label and hint.

Each source module declares how it is shown (`SourceSpec`), so the interface shows any source
without knowing it, and adding a source changes neither the core nor the interface. Logos travel
as data URLs: the API stays signed in only, and the interface's Content-Security-Policy already
allows `data:` images.
"""

import base64
from functools import cache
from pathlib import Path

from fastapi import APIRouter
from pydantic import BaseModel, Field

from indijobhunter.sources import SOURCE_REGISTRY
from indijobhunter.sources.base import SourceSpec, number_options

router = APIRouter(tags=["sources"])

_IMAGE_TYPES = {".svg": "image/svg+xml", ".png": "image/png"}


class Translations(BaseModel):
    """A short text in each language of the interface."""

    en: str
    fr: str


class SourceOption(BaseModel):
    """One option of a source, set on the Sources page: a number between its bounds, under
    `sources.<source>.<name>` of the settings."""

    name: str
    default: float
    minimum: float
    maximum: float
    label: Translations
    hint: Translations = Field(description="What the option changes for the user.")


class SourceInfo(BaseModel):
    """How the interface shows one source."""

    name: str = Field(description="The source's name in offers, runs and settings (`free_work`).")
    display_name: str = Field(description="The site's name as people write it (`Free-Work`).")
    logo: str | None = Field(default=None, description="The site's icon, as a data URL.")
    logo_on_dark: str | None = Field(
        default=None, description="A variant of the icon for the dark theme, as a data URL."
    )
    description: Translations = Field(
        description="What the site offers, for the user choosing their sources."
    )
    options: list[SourceOption] = Field(description="Its options but its switch, in order.")
    remote_only: bool = Field(
        description="A site of remote work only, which a run leaves out while the profile "
        "refuses full remote."
    )


@cache
def _data_url(path: Path) -> str:
    encoded = base64.b64encode(path.read_bytes()).decode("ascii")
    return f"data:{_IMAGE_TYPES[path.suffix]};base64,{encoded}"


def _options_of(spec: SourceSpec) -> list[SourceOption]:
    options = []
    for option in number_options(spec.options_model):
        text = spec.options_text[option.name]
        options.append(
            SourceOption(
                name=option.name,
                default=option.default,
                minimum=option.minimum,
                maximum=option.maximum,
                label=Translations(en=text.label["en"], fr=text.label["fr"]),
                hint=Translations(en=text.hint["en"], fr=text.hint["fr"]),
            )
        )
    return options


@router.get("/sources", response_model=list[SourceInfo])
def list_sources() -> list[SourceInfo]:
    """Every source of the deployment, switched on or not: an offer or a run may name a source
    switched off since."""
    return [
        SourceInfo(
            name=spec.name,
            display_name=spec.display_name or spec.name,
            logo=_data_url(spec.logo) if spec.logo else None,
            logo_on_dark=_data_url(spec.logo_on_dark) if spec.logo_on_dark else None,
            description=Translations(
                en=spec.description.get("en", ""), fr=spec.description.get("fr", "")
            ),
            options=_options_of(spec),
            remote_only=spec.remote_only,
        )
        for spec in SOURCE_REGISTRY.values()
    ]
