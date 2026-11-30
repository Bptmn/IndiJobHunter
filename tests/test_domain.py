from datetime import UTC, datetime

import pytest
from pydantic import ValidationError

from indijobhunter.domain.items import (
    OfferCandidate,
    RawItem,
)
from indijobhunter.domain.output import (
    EVENT_ADAPTER,
    OfferStatus,
    QualifiedOffer,
    SourceErrorKind,
    SourceFailedEvent,
)
from indijobhunter.domain.results import StepCost


def _candidate() -> OfferCandidate:
    return OfferCandidate(
        candidate_id="demo:1",
        source="demo",
        native_id="1",
        url=None,
        published_at=datetime(2026, 1, 1, tzinfo=UTC),
        title="Mission",
        text="",
    )


def test_event_roundtrip_by_discriminator():
    event = SourceFailedEvent(
        schema_version="1.0",
        run_id="r1",
        profile_key="p1",
        emitted_at=datetime(2026, 1, 1, tzinfo=UTC),
        type="source_failed",
        source="demo",
        error_kind=SourceErrorKind.NETWORK,
        message="boom",
    )
    parsed = EVENT_ADAPTER.validate_json(event.model_dump_json())
    assert isinstance(parsed, SourceFailedEvent)


def test_total_cost_ignores_unknown_costs():
    offer = QualifiedOffer(
        offer_id="o1",
        run_id="r1",
        title="Mission",
        published_at=datetime(2026, 1, 1, tzinfo=UTC),
        sources=["demo"],
        candidate=_candidate(),
        status=OfferStatus.QUALIFIED,
        costs=[
            StepCost(step="a", model="m", cost_usd=0.01),
            StepCost(step="b", model="m", cost_usd=None),
            StepCost(step="c", model="m", cost_usd=0.02),
        ],
    )
    assert offer.total_cost_usd == pytest.approx(0.03)
    assert "total_cost_usd" in offer.model_dump()


def test_naive_published_at_is_rejected():
    with pytest.raises(ValidationError):
        RawItem(
            source="demo",
            native_id="1",
            published_at=datetime(2026, 1, 1),  # noqa: DTZ001
        )
