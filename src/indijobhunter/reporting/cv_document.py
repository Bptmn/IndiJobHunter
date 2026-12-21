"""The tailored CV drawn as a document: a PDF to send, and an image of its page to preview.

One fixed template (`cv.typ`, Typst), one column, its fonts those Typst carries, so the page looks
the same on every machine. The content comes from `CvContent` (analysis/cv_tailoring.py), the name
and the contact from the profile: the template lays out whatever text it is given, and the code
makes it hold one page (`fit_cv`):
- first the layout tightens, from roomy to its tightest (`DENSITIES`): margins, type and spacing;
- then, at its tightest, the last highlight of the position that has the most goes, the oldest
  position first among equals, down to one highlight each;
- then the oldest position shown in full moves to one line in "Other experience", keeping its
  place in the order.
What was left out is returned, for the interface to say so in its own words (`LeftOut`).
Drawing takes a few tens of milliseconds per try.
"""

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

import typst
from pydantic import BaseModel

from indijobhunter.analysis.cv_tailoring import CvContent
from indijobhunter.config.profile import Profile

TEMPLATE = Path(__file__).with_name("cv.typ")
# From roomy to tightest: the first that holds one page is kept.
DENSITIES = (1.0, 0.75, 0.5, 0.25, 0.0)
# The preview's resolution: an A4 page some 900 pixels wide, sharp in the interface's window.
PREVIEW_PPI = 110


class LeftOut(BaseModel):
    """One thing the fitting took out: a highlight (`text` is the line) or a position moved to one
    line (`text` is its role)."""

    kind: Literal["highlight", "position"]
    text: str


@dataclass(frozen=True)
class FittedCv:
    """The CV as it holds one page, the density it is set at, and the highlights and positions
    that were left out for it (empty when it held as written)."""

    content: CvContent
    density: float
    left_out: list[LeftOut] = field(default_factory=list)


def contact_of(profile: Profile) -> list[str]:
    """The contact a CV shows, from the profile alone: it never reaches a model."""
    cv = profile.cv
    return [part for part in (cv.location, cv.email, cv.phone, *cv.links) if part]


def _inputs(content: CvContent, profile: Profile, density: float) -> dict[str, str]:
    data: dict[str, Any] = {
        "name": profile.identity.name,
        "contact": contact_of(profile),
        **content.model_dump(mode="json"),
    }
    return {"cv": json.dumps(data, ensure_ascii=False), "density": str(density)}


def _template() -> bytes:
    return TEMPLATE.read_bytes()


def page_count(content: CvContent, profile: Profile, density: float) -> int:
    pages = typst.query(
        _template(),
        "<pages>",
        field="value",
        one=True,
        ignore_system_fonts=True,
        sys_inputs=_inputs(content, profile, density),
    )
    return int(pages)


def _without_one_line(content: CvContent) -> tuple[CvContent, LeftOut] | None:
    """The CV with one line less, as the module's docstring orders it, and what went; None when
    nothing is left to take."""
    positions = list(content.positions)
    longest = max((len(p.highlights) for p in positions), default=0)
    if longest == 0:
        return None
    # The oldest among those with the most highlights: positions are newest first. At one
    # highlight each, that is the oldest shown in full, which its last line leaves on one line.
    index = max(i for i, p in enumerate(positions) if len(p.highlights) == longest)
    position = positions[index]
    positions[index] = position.model_copy(update={"highlights": position.highlights[:-1]})
    shorter = content.model_copy(update={"positions": positions})
    if longest > 1:
        return shorter, LeftOut(kind="highlight", text=position.highlights[-1])
    return shorter, LeftOut(kind="position", text=position.role)


def fit_cv(content: CvContent, profile: Profile) -> FittedCv:
    """The CV at the roomiest density that holds one page, after taking out lines when even the
    tightest does not (the module's docstring). A CV that cannot hold one page with every
    position on one line is returned at its tightest, on two."""
    for density in DENSITIES:
        if page_count(content, profile, density) == 1:
            return FittedCv(content, density)
    tightest = DENSITIES[-1]
    left_out: list[LeftOut] = []
    while page_count(content, profile, tightest) > 1:
        shorter = _without_one_line(content)
        if shorter is None:
            break
        content, gone = shorter
        left_out.append(gone)
    return FittedCv(content, tightest, left_out)


def draw_pdf(fitted: FittedCv, profile: Profile) -> bytes:
    pdf = typst.compile(
        _template(),
        ignore_system_fonts=True,
        sys_inputs=_inputs(fitted.content, profile, fitted.density),
    )
    assert isinstance(pdf, bytes)
    return pdf


def draw_preview(fitted: FittedCv, profile: Profile) -> bytes:
    """The CV's first page as a PNG image."""
    image: Any = typst.compile(
        _template(),
        format="png",
        ppi=PREVIEW_PPI,
        ignore_system_fonts=True,
        sys_inputs=_inputs(fitted.content, profile, fitted.density),
    )
    # One page gives one image; two, a list of them.
    first = image[0] if isinstance(image, list) else image
    assert isinstance(first, bytes)
    return first
