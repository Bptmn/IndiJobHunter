"""The demo mode (docs/deployment.md, "A demo instance"): when it is on, what it refuses, its hourly
reset, its synthetic data and the routes it opens without a session (the data written to the
database is checked in test_demo_database)."""

import shutil
from datetime import UTC, datetime, time, timedelta
from pathlib import Path

import pytest
from api_services import api_services
from fastapi.testclient import TestClient

from indijobhunter.analysis.application_draft import MAX_DRAFT_CHARS
from indijobhunter.api import create_app
from indijobhunter.api.demo import (
    SECRETS_A_DEMO_REFUSES,
    DemoReset,
    DemoSettingError,
    demo_mode_of,
    secrets_set,
)
from indijobhunter.api.demo_data import (
    DEMO_DECISIONS,
    DEMO_DRAFTS,
    DEMO_KEYWORDS,
    DEMO_OPENED,
    DEMO_PROFILE,
    DEMO_RUNS,
    demo_runs,
)
from indijobhunter.config.parameter_store import FileParameterStore
from indijobhunter.domain.output import OfferStatus, QualifiedOffer

ROOT = Path(__file__).parent.parent
# The example profile and settings, only read.
EXAMPLE = FileParameterStore(
    ROOT / "profiles" / "example.profile.yaml", ROOT / "settings.example.yaml"
)


@pytest.mark.parametrize(
    ("value", "demo"),
    [(None, False), ("", False), ("false", False), ("true", True), (" TRUE ", True)],
)
def test_a_demo_is_asked_for_in_so_many_words(value: str | None, demo: bool) -> None:
    environment = {} if value is None else {"INDIJOBHUNTER_DEMO": value}
    assert demo_mode_of(environment) is demo


def test_a_demo_setting_that_says_neither_is_refused() -> None:
    with pytest.raises(DemoSettingError, match="INDIJOBHUNTER_DEMO is true or false"):
        demo_mode_of({"INDIJOBHUNTER_DEMO": "yes"})


def test_a_demo_names_every_key_or_session_its_environment_holds() -> None:
    environment = dict.fromkeys(SECRETS_A_DEMO_REFUSES, "set") | {"LINKEDIN_LI_AT": " "}
    assert secrets_set(environment) == [n for n in SECRETS_A_DEMO_REFUSES if n != "LINKEDIN_LI_AT"]
    assert secrets_set({"INDIJOBHUNTER_APP_PASSWORD": "a-password-of-the-app"}) == []


def test_the_demo_is_written_again_at_every_check_an_hour_apart() -> None:
    resets: list[int] = []
    reset = DemoReset(lambda: resets.append(1))
    assert reset._check_interval == 3600
    assert reset.check() is True
    assert reset.check() is True
    assert len(resets) == 2


def test_a_failed_reset_is_tried_again_at_the_next_check_and_never_stops_the_thread() -> None:
    calls: list[int] = []

    def reset() -> None:
        calls.append(1)
        if len(calls) == 1:
            raise ConnectionError("database down")

    demo = DemoReset(reset)
    demo._stopped.set()  # one pass of the thread's loop, then it returns
    demo._check_until_stopped()  # the error is logged, not raised
    assert demo.check() is True
    assert len(calls) == 2


def test_the_demo_s_runs_add_up_as_history_reads_them() -> None:
    now = datetime.now(UTC)
    runs = demo_runs(now)
    assert len(runs) == len(DEMO_RUNS)
    for run in runs:
        summary = run.summary
        assert summary.started_at < summary.finished_at <= now
        assert summary.offers_by_status[OfferStatus.QUALIFIED] == len(run.offers) > 0
        # What was collected is what was already seen, merged, kept or set aside.
        new = sum(summary.offers_by_status.values())
        assert summary.already_seen_count > 0
        collected = summary.already_seen_count + summary.merged_count + new
        assert collected == sum(summary.items_by_source.values())
        stopped = sum(sum(reasons.values()) for reasons in summary.stopped_by_step.values())
        assert stopped == summary.offers_by_status[OfferStatus.EXCLUDED]
        for offer in run.offers:
            assert offer.run_id == summary.run_id
            assert offer.published_at is not None and offer.published_at < summary.started_at
            assert offer.score is not None
            assert set(offer.sources) <= set(summary.items_by_source)
    finished = [run.summary.finished_at for run in runs]
    assert finished == sorted(finished), "oldest first, as History lists them from the end"


def test_the_latest_run_of_a_reset_just_after_midnight_still_ended_today() -> None:
    """A demo's day is UTC's: its latest offers stay new today whenever it is reset."""
    midnight = datetime.combine(datetime.now(UTC).date(), time.min, tzinfo=UTC)
    latest = demo_runs(midnight + timedelta(minutes=5))[-1].summary
    assert latest.finished_at >= midnight
    later = demo_runs(midnight + timedelta(hours=9))[-1].summary
    assert later.finished_at == midnight + timedelta(hours=9, minutes=-15)


def test_the_demo_s_runs_differ_in_length_cost_and_time_of_day() -> None:
    summaries = [run.summary for run in demo_runs(datetime.now(UTC))]
    lengths = {summary.finished_at - summary.started_at for summary in summaries}
    costs = {summary.total_cost_usd for summary in summaries}
    assert len(lengths) == len(costs) == len(summaries)
    # The latest run's time follows the reset's; the older ones each keep their own.
    assert summaries[0].finished_at.time() != summaries[1].finished_at.time()
    for summary in summaries:
        # Within a real run's range (docs/README.md, "A run in numbers").
        length = summary.finished_at - summary.started_at
        assert timedelta(minutes=5) <= length <= timedelta(minutes=15)
        assert 0.05 <= summary.total_cost_usd <= 0.09


@pytest.mark.parametrize(("hour", "minute"), [(0, 5), (1, 0), (12, 0), (23, 30)])
def test_the_demo_s_runs_end_one_a_day_over_the_last_three_days(hour: int, minute: int) -> None:
    """Whatever the hour of the reset, History shows a run two days ago, one yesterday and one
    today."""
    today = datetime.now(UTC).date()
    now = datetime.combine(today, time(hour, minute), tzinfo=UTC)
    days = [run.summary.finished_at.date() for run in demo_runs(now)]
    assert days == [today - timedelta(days=2), today - timedelta(days=1), today]


def test_english_offers_lead_the_offers_to_review() -> None:
    """An international visitor meets English first: the inbox lists the best score first."""
    decided = {decision.native_id for decision in DEMO_DECISIONS}
    to_review = sorted(
        (
            o
            for run in demo_runs(datetime.now(UTC))
            for o in run.offers
            if o.candidate.native_id not in decided
        ),
        key=lambda offer: -_score(offer),
    )
    leading = [offer.candidate.facts.language for offer in to_review[:4]]
    assert leading == ["en"] * 4
    assert _score(to_review[3]) > _score(to_review[4]), (
        "no tie with the first offer in another language"
    )


def _score(offer: QualifiedOffer) -> int:
    assert offer.score is not None
    return offer.score.score


def test_the_demo_s_person_is_the_example_profile_s() -> None:
    """Copied, as the image holds no `profiles/`: the two stay the same."""
    example = EXAMPLE.load_profile()
    # YAML's folded summary ends on a line break, which the copy leaves out.
    summary = example.identity.summary.strip()
    assert (
        example.model_copy(
            update={"identity": example.identity.model_copy(update={"summary": summary})}
        )
        == DEMO_PROFILE
    )
    assert EXAMPLE.load_search_keywords() == DEMO_KEYWORDS


def test_the_demo_s_offers_are_distinct_and_lead_only_to_example_com() -> None:
    offers = [offer for run in demo_runs(datetime.now(UTC)) for offer in run.offers]
    assert len({offer.offer_id for offer in offers}) == len(offers)
    for offer in offers:
        for url in [offer.candidate.url, *offer.urls_by_source.values()]:
            assert url.startswith("https://example.com/demo/"), url


def test_every_decision_of_the_demo_is_on_one_of_its_offers() -> None:
    native_ids = {o.candidate.native_id for run in demo_runs(datetime.now(UTC)) for o in run.offers}
    decided = [decision.native_id for decision in DEMO_DECISIONS]
    assert len(set(decided)) == len(decided)
    assert set(decided) <= native_ids
    assert set(DEMO_OPENED) <= native_ids - set(decided)
    dismissed = [d for d in DEMO_DECISIONS if d.status == "dismissed"]
    assert dismissed and all(d.reason is not None for d in dismissed)


def test_the_demo_s_draft_is_on_one_of_its_offers_and_as_long_as_the_api_keeps() -> None:
    native_ids = {o.candidate.native_id for run in demo_runs(datetime.now(UTC)) for o in run.offers}
    assert DEMO_DRAFTS
    for draft in DEMO_DRAFTS:
        assert draft.native_id in native_ids
        assert 0 < len(draft.text) <= MAX_DRAFT_CHARS
        assert DEMO_PROFILE.identity.name in draft.text


def test_a_demo_opens_every_route_without_signing_in() -> None:
    client = TestClient(create_app(api_services(EXAMPLE, demo=True)))
    me = client.get("/me")
    assert me.status_code == 200
    assert me.json()["demo"] is True
    assert client.get("/profile").status_code == 200


def test_outside_a_demo_the_routes_still_need_a_session() -> None:
    client = TestClient(create_app(api_services(EXAMPLE)))
    assert client.get("/me").status_code == 401


def test_a_demo_refuses_to_delete_what_every_visitor_shares_or_switch_the_daily_run_on(
    tmp_path: Path,
) -> None:
    profile = tmp_path / "example.profile.yaml"
    shutil.copy(EXAMPLE.profile_path, profile)
    settings = tmp_path / "settings.yaml"
    shutil.copy(EXAMPLE.settings_path, settings)
    deleted: list[str] = []
    services = api_services(
        FileParameterStore(profile, settings),
        demo=True,
        delete_all_data=lambda: deleted.append("everything"),
    )
    client = TestClient(create_app(services))

    for refused in (
        client.delete("/data"),
        client.delete("/stored-offers", params={"tab": "to_review"}),
        client.patch("/settings", json={"daily_run_enabled": True}),
    ):
        assert refused.status_code == 403
        assert refused.json()["detail"].startswith("The demo does not offer this")
    assert deleted == []
    assert client.get("/settings").json()["daily_run_enabled"] is False
    # Every other setting still changes, as a visitor tries the app; the daily run stays off.
    changed = client.patch("/settings", json={"min_score_shown": 70, "daily_run_enabled": False})
    assert changed.status_code == 200
    assert changed.json()["min_score_shown"] == 70
