"""The models a step can use: OpenRouter's catalog, from which the Settings page offers each step's
model, and the model the code sets for each step, chosen by the model benchmark for the offer
steps (`docs/models-and-costs.md`). The chosen model itself is a setting (`PATCH /settings`).
"""

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from indijobhunter.api.models import ErrorResponse, Responses
from indijobhunter.api.services import Services
from indijobhunter.config.settings import StepModelConfig, default_settings
from indijobhunter.llm.openrouter_catalog import CatalogModel, CatalogUnavailable

router = APIRouter(tags=["models"])

CATALOG_UNAVAILABLE: Responses = {
    502: {"model": ErrorResponse, "description": "OpenRouter's catalog could not be read."}
}


class ModelChoices(BaseModel):
    """What the Settings page offers for each step's model."""

    models: list[CatalogModel] = Field(
        description="OpenRouter's models that take a forced tool call from a provider that keeps "
        "nothing of it, by name."
    )
    defaults: dict[str, StepModelConfig] = Field(
        description="Each step's model and fallback in the code, chosen by the model benchmark "
        "for the offer steps."
    )


@router.get("/models", response_model=ModelChoices, responses=CATALOG_UNAVAILABLE)
def list_model_choices(services: Services) -> ModelChoices:
    """OpenRouter's models a step can use, read at most once a day, and each step's default."""
    try:
        models = services.model_catalog.models()
    except CatalogUnavailable as error:
        raise HTTPException(502, "OpenRouter's list of models could not be read") from error
    return ModelChoices(models=models, defaults=default_settings().models)
