"""Base of every parameter model: unknown keys are errors, never silently ignored."""

from pydantic import BaseModel, ConfigDict


class StrictModel(BaseModel):
    """A parameter model that rejects unknown keys, so a typo is reported instead of ignored."""

    model_config = ConfigDict(extra="forbid")
