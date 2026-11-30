"""Base of every parameter model: unknown keys are errors, never silently ignored; and the
languages of the interface, which several parameters name."""

from typing import Literal

from pydantic import BaseModel, ConfigDict

# The languages of the interface, English by default (docs/decisions.md, "English by default,
# French as an option").
Language = Literal["en", "fr"]
DEFAULT_LANGUAGE: Language = "en"


class StrictModel(BaseModel):
    """A parameter model that rejects unknown keys, so a typo is reported instead of ignored."""

    model_config = ConfigDict(extra="forbid")
