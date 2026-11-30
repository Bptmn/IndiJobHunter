"""The link from an offer to its spans in LangSmith: the project's runs filtered on the
offer's `offer_id` metadata, over the 14 days LangSmith keeps."""

import json
from datetime import UTC, datetime
from urllib.parse import parse_qs, urlsplit

import pytest
from api_services import api_services
from fastapi.testclient import TestClient
from sign_in import sign_in_headers

from indijobhunter.api import create_app
from indijobhunter.api.trace_links import offer_trace_url
from indijobhunter.config.settings import Settings, default_settings
from indijobhunter.domain.items import OfferCandidate
from indijobhunter.domain.output import OfferStatus, QualifiedOffer
from indijobhunter.domain.results import ScoreResult
from indijobhunter.reporting.inbox import InboxOffer, OfferDetail, Tracking

PROJECT = "https://eu.smith.langchain.com/o/00000000-0000-4000-8000-000000000001/projects/p/00000000-0000-4000-8000-000000000002"
RUN_ID = "01a17c78-045d-7327-9d25-4182fdd2f4a9"


STARTED = datetime(2026, 11, 9, 17, 37, 55, 739575, tzinfo=UTC)


def test_the_link_opens_the_runs_trace_filtered_on_the_offer() -> None:
    url = offer_trace_url(f"{PROJECT}?tab=0", 'fw-"12"', RUN_ID, STARTED)
    parts = urlsplit(url)
    assert f"{parts.scheme}://{parts.netloc}{parts.path}" == PROJECT  # the pasted query is dropped
    query = parse_qs(parts.query)
    assert query["peek"] == query["peeked_trace"] == [RUN_ID]  # a run's trace has the run's id
    assert query["start_time"] == ["2026-11-09T17:37:55.739575Z"]
    assert query["peek_project"] == ["00000000-0000-4000-8000-000000000002"]
    assert query["run_detail_filter"] == ['"fw-\\"12\\""']


def test_without_the_runs_start_the_link_lists_the_offers_runs() -> None:
    query = parse_qs(urlsplit(offer_trace_url(PROJECT, 'fw-"12"', RUN_ID, None)).query)
    assert query["runview"] == ["runs"]
    assert json.loads(query["timeModel"][0]) == {"duration": "14d"}
    assert json.loads(query["searchModel"][0]) == {
        "filter": 'and(eq(metadata_key, "offer_id"), eq(metadata_value, "fw-\\"12\\""))'
    }
    assert "peek" not in query


class OneOffer:
    """The inbox of a user with one offer, as `PostgresInbox.read_offer` answers it."""

    def run_started_at(self, run_id: str) -> datetime | None:
        return STARTED if run_id == RUN_ID else None

    def read_offer(
        self, offer_id: str, *, archive_after_days: int, time_zone: str
    ) -> OfferDetail | None:
        if offer_id != "fw-12":
            return None
        when = datetime(2026, 10, 27, 7, tzinfo=UTC)
        offer = QualifiedOffer(
            offer_id="fw-12",
            run_id=RUN_ID,
            title="Ingénieur IA",
            published_at=when,
            sources=["free_work"],
            candidate=OfferCandidate(
                candidate_id="free_work:12",
                source="free_work",
                native_id="12",
                url=None,
                published_at=when,
                title="Ingénieur IA",
                text="",
            ),
            status=OfferStatus.QUALIFIED,
            score=ScoreResult(score=80, criteria=[], justification=""),
        )
        return OfferDetail(
            offer=offer, summary=InboxOffer.of(offer, "to_review"), tracking=Tracking()
        )


class DefaultSettings:
    """The parameters of a user who never changed a setting."""

    def load_settings(self) -> Settings:
        return default_settings()


def _client(project_url: str | None) -> TestClient:
    services = api_services(
        DefaultSettings(),  # type: ignore[arg-type,return-value]
        inbox=OneOffer(),  # type: ignore[arg-type,return-value]
        langsmith_project_url=project_url,
    )
    return TestClient(create_app(services))


@pytest.mark.parametrize(("project_url", "linked"), [(PROJECT, True), (None, False)])
def test_every_user_gets_the_link_when_the_project_is_named(
    project_url: str | None, linked: bool
) -> None:
    detail = _client(project_url).get("/offers/fw-12", headers=sign_in_headers())
    assert detail.status_code == 200, detail.text
    trace_url = detail.json()["trace_url"]
    assert (trace_url is not None) is linked
    if linked:
        assert trace_url.startswith(f"{PROJECT}?peek={RUN_ID}&")
