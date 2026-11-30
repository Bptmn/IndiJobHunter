"""Cost of LLM calls: the cost OpenRouter reports for each call, else unknown (never a made-up
zero).
"""

from collections.abc import Mapping
from typing import Any

from langchain_core.messages import AIMessage

from indijobhunter.config.settings import ModelSpec
from indijobhunter.domain.results import StepCost


def step_cost_from_message(step: str, spec: ModelSpec, message: AIMessage) -> StepCost:
    """Build a StepCost from one call's answer: its tokens, and the cost OpenRouter reported."""
    usage: Mapping[str, Any] = message.usage_metadata or {}
    reported = (message.response_metadata or {}).get("cost")
    return StepCost(
        step=step,
        model=spec.model,
        input_tokens=int(usage.get("input_tokens", 0) or 0),
        output_tokens=int(usage.get("output_tokens", 0) or 0),
        cost_usd=float(reported) if reported is not None else None,
    )


def sum_step_costs(final_spec: ModelSpec, costs: list[StepCost]) -> StepCost:
    """Sum the costs of every attempt of one step; the model is the final spec's."""
    priced = [c.cost_usd for c in costs if c.cost_usd is not None]
    return StepCost(
        step=costs[-1].step,
        model=final_spec.model,
        input_tokens=sum(c.input_tokens for c in costs),
        output_tokens=sum(c.output_tokens for c in costs),
        cost_usd=sum(priced) if priced else None,
    )
