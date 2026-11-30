"""The model benchmark: the sample (code filters, spread over the sources, details read), the
comparisons with the reference, and the budget that stops the calls."""

import random
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from fakes import FakeSource, ScriptedLLM, realistic_llm

from indijobhunter.analysis.relevance import RelevanceOutput
from indijobhunter.config.profile import Profile
from indijobhunter.config.settings import RelevanceConfig
from indijobhunter.domain.items import (
    ExtractedOffer,
    MissionDuration,
    RawItem,
    RemotePolicy,
    SourceFacts,
    TimeZoneRequirement,
    WorkMode,
)
from indijobhunter.domain.results import RelevanceVerdict
from indijobhunter.evals.benchmark import (
    Budget,
    benchmark_models,
    collect_sample,
    draw_by_volume,
    extraction_measures,
    format_report,
    load_sample,
    relevance_measures,
    save_sample,
    spearman,
)

NOW = datetime.now(UTC)


def _item(source: str, native_id: str, title: str, **facts: object) -> RawItem:
    return RawItem(
        source=source,
        native_id=native_id,
        url=f"https://{source}.example.test/{native_id}",
        published_at=NOW - timedelta(hours=1),
        title=title,
        text=f"{title}. Mission longue.",
        facts=SourceFacts(remote_policy=RemotePolicy.FULL_REMOTE, **facts),  # type: ignore[arg-type]
        has_full_details=False,
    )


def test_the_draw_follows_each_source_volume() -> None:
    by_source = {"big": list(range(90)), "small": list(range(10)), "empty": []}
    drawn = draw_by_volume(by_source, 20, random.Random(0))
    assert len(drawn) == 20
    assert sum(1 for item in drawn if item in by_source["small"]) >= 1
    assert draw_by_volume({"a": [1, 2]}, 20, random.Random(0)) == [1, 2]  # all when few


def test_the_sample_keeps_what_the_code_filters_let_through_with_details(
    profile: Profile,
) -> None:
    excluded_title = profile.title_exclusions[0]
    linkedin = FakeSource(
        "linkedin",
        [
            _item("linkedin", "1", "Ingénieur IA Agents"),
            _item("linkedin", "2", f"Poste {excluded_title}"),  # stopped by the title filter
        ],
        supports_keywords=True,
        details={"1": "Full text of the mission."},
    )
    sample, available = collect_sample(
        [linkedin], profile, ["IA"], NOW - timedelta(days=2), max_offers=10
    )
    assert available == {"linkedin": 1}
    assert linkedin.fetch_keywords == [["IA"]]
    [offer] = sample
    assert offer.listed.text.startswith("Ingénieur IA Agents")  # relevance reads the listing
    assert offer.detailed.text == "Full text of the mission."
    assert offer.detailed.has_full_details


def test_a_sample_round_trips_through_its_file(profile: Profile, tmp_path: Path) -> None:
    source = FakeSource("free_work", [_item("free_work", "7", "Développeur LLM")])
    sample, _ = collect_sample([source], profile, [], NOW - timedelta(days=1), 5)
    save_sample(sample, tmp_path / "sample.jsonl")
    assert load_sample(tmp_path / "sample.jsonl") == sample


def _verdict(rating: int, threshold: int = 5) -> RelevanceVerdict:
    return RelevanceVerdict(
        rating=rating, reason="", passed=rating >= threshold, read_full_text=True
    )


def test_relevance_counts_the_good_offers_a_model_drops() -> None:
    reference = [_verdict(8), _verdict(7), _verdict(2), None]
    candidate = [_verdict(8), _verdict(3), _verdict(6), _verdict(9)]
    measures = relevance_measures(reference, candidate)
    assert measures["false_drops"] == 1  # the reference keeps the second, the model drops it
    assert measures["false_drop_rate"] == 0.5
    assert measures["false_keep_rate"] == 1.0
    assert measures["agreement"] == pytest.approx(1 / 3)  # the unanswered offer does not count
    assert measures["rating_gap"] == pytest.approx((0 + 4 + 4) / 3)


def test_extraction_compares_the_facts_the_filters_decide_on() -> None:
    reference = ExtractedOffer(
        daily_rate_max=600, language="fr", work_mode=WorkMode(remote_policy=RemotePolicy.HYBRID)
    )
    close_rate = reference.model_copy(update={"daily_rate_max": 590})  # within 5%
    wrong_mode = reference.model_copy(
        update={"work_mode": WorkMode(remote_policy=RemotePolicy.FULL_REMOTE)}
    )
    measures = extraction_measures([reference, reference], [close_rate, wrong_mode])
    assert measures["daily_rate_max"] == 1.0
    assert measures["remote_policy"] == 0.5


def test_extraction_compares_every_fact_a_qualification_filter_excludes_on() -> None:
    # A model weak on the duration, the time zone, the remote regions or an hourly rate would
    # otherwise score as well as the reference, though each can exclude an offer.
    reference = ExtractedOffer(
        work_mode=WorkMode(remote_policy=RemotePolicy.FULL_REMOTE, remote_regions=["FR"]),
        duration=MissionDuration.LONG,
        hourly_rate_max=80,
        time_zone=TimeZoneRequirement(utc_offset_min=-5, utc_offset_max=-5, quote="US Eastern"),
    )
    other = ExtractedOffer(
        work_mode=WorkMode(remote_policy=RemotePolicy.FULL_REMOTE, remote_regions=["150"]),
        duration=MissionDuration.SHORT,
        hourly_rate_max=40,
        time_zone=TimeZoneRequirement(utc_offset_min=0, utc_offset_max=1, quote="CET"),
    )
    same_zones = reference.model_copy(
        update={
            "time_zone": TimeZoneRequirement(
                utc_offset_min=-5, utc_offset_max=-5, quote="New York hours"
            )
        }
    )
    measures = extraction_measures([reference, reference], [other, same_zones])
    for name in ("remote_regions", "duration", "hourly_rate_max", "time_zone"):
        assert measures[name] == 0.5, name
    assert measures["remote_policy"] == 1.0


def test_spearman_handles_ties_and_flat_series() -> None:
    assert spearman([1, 2, 3, 4], [10, 20, 30, 40]) == pytest.approx(1.0)
    assert spearman([1, 2, 3, 4], [40, 30, 20, 10]) == pytest.approx(-1.0)
    assert spearman([1, 2, 2, 3], [1, 2, 2, 3]) == pytest.approx(1.0)
    assert spearman([1, 2, 3], [5, 5, 5]) is None
    assert spearman([1, 2], [1, 2]) is None


def _sample(profile: Profile) -> list:
    source = FakeSource(
        "linkedin",
        [
            _item("linkedin", "1", "Ingénieur IA Agents"),
            _item("linkedin", "2", "Support utilisateurs"),  # rated 1 by the scripted models
            _item("linkedin", "3", "Développeur LLM"),
        ],
    )
    sample, _ = collect_sample([source], profile, [], NOW - timedelta(days=1), 10)
    return sample


def test_candidates_are_compared_with_the_reference_on_each_step(profile: Profile) -> None:
    def always_keeps(step: str, model: str) -> ScriptedLLM:
        llm = realistic_llm(profile)
        if model == "keeps-everything":
            llm.handlers["relevance"] = lambda schema, messages: RelevanceOutput(
                rating=9, reason="always"
            )
        return llm

    report = benchmark_models(
        _sample(profile),
        profile,
        RelevanceConfig(threshold=5),
        reference="strong",
        candidates={
            "relevance": ["same", "keeps-everything"],
            "extract": ["same"],
            "score": ["same"],
        },
        budget=Budget(1.0),
        client=always_keeps,
    )
    assert report.relevant_offers == 2  # the support offer is dropped by the reference
    by_model = {(r.step, r.model): r for r in report.results}
    assert by_model[("relevance", "same")].measures["agreement"] == 1.0
    assert by_model[("relevance", "keeps-everything")].measures["false_keep_rate"] == 1.0
    assert by_model[("extract", "same")].measures["fields_matched"] == 1.0
    assert by_model[("score", "same")].measures["score_gap"] == 0
    assert by_model[("score", "same")].calls == 2
    assert report.spent_usd == pytest.approx(0.001 * (3 + 2 + 2 + 3 + 3 + 2 + 2))
    assert "### relevance" in format_report(report)


def test_calls_stop_once_the_budget_is_spent(profile: Profile) -> None:
    report = benchmark_models(
        _sample(profile),
        profile,
        RelevanceConfig(threshold=5),
        reference="strong",
        candidates={"relevance": ["cheap"]},
        budget=Budget(0.003),  # the reference's three relevance calls spend it all
        client=lambda step, model: realistic_llm(profile),
        max_workers=1,
    )
    by_model = {(r.step, r.model): r for r in report.results}
    assert by_model[("relevance", "strong")].answered == 3
    assert by_model[("relevance", "cheap")].skipped == 3
    assert by_model[("relevance", "cheap")].cost_usd == 0
