import os

import pytest
from langchain_core.messages import HumanMessage
from pydantic import BaseModel

from indijobhunter.config.settings import default_settings
from indijobhunter.llm.client import RoutedLLMClient


class Ping(BaseModel):
    ok: bool


@pytest.mark.live
@pytest.mark.skipif(not os.environ.get("OPENROUTER_API_KEY"), reason="OPENROUTER_API_KEY not set")
def test_openrouter_structured_output_reports_cost() -> None:
    client = RoutedLLMClient(default_settings().models)
    result = client.invoke_structured(
        "relevance", Ping, [HumanMessage("Reply with ok set to true.")], {"purpose": "live-test"}
    )
    assert result.parsed.ok is True
    assert result.cost.cost_usd is not None
