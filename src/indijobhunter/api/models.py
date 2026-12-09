"""The API's error bodies, which `create_app` answers, and the error responses several route
modules declare. A body or a response that serves one route module lives beside its routes."""

from typing import Any

from pydantic import BaseModel, Field

from indijobhunter.config.errors import ConfigIssue
from indijobhunter.llm.client import AccountRefusal


class ErrorResponse(BaseModel):
    """A refusal or a failure, in a sentence written for the user."""

    detail: str


class LLMErrorResponse(BaseModel):
    """A failed LLM step: a fixed text with what its attempts cost."""

    detail: str
    account_refusal: AccountRefusal | None = Field(
        default=None,
        description="Why the model provider refused the app's account (its key, its credit), for"
        " the user to act; none when the step failed otherwise.",
    )


class ConfigErrorResponse(BaseModel):
    """Invalid parameters or an invalid request: every problem, located by dotted field path (as
    `validate` prints), never with the value sent."""

    detail: str
    source: str = Field(
        description="What was validated: a file name, profile or settings, or request (a body, a"
        " query or a path checked against the route's declared models)"
    )
    issues: list[ConfigIssue]


# Error responses of the routes, for the OpenAPI documentation.
Responses = dict[int | str, dict[str, Any]]
NOT_FOUND: Responses = {404: {"model": ErrorResponse}}
INVALID: Responses = {422: {"model": ConfigErrorResponse}}
CONFLICT: Responses = {
    409: {"model": ErrorResponse, "description": "A run is in progress, or the API is restarting."}
}
BUSY: Responses = {
    503: {"model": ErrorResponse, "description": "Another session holds the database: try again."}
}
DEMO_REFUSAL: Responses = {
    403: {"model": ErrorResponse, "description": "A demo does not offer it: visitors share it."}
}
LLM_FAILED: Responses = {502: {"model": LLMErrorResponse, "description": "The LLM step failed."}}
