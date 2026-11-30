from datetime import UTC, datetime

import pytest

from indijobhunter.dedup import (
    canonical_url,
    dedup_keys,
    fuzzy_find,
    native_key,
    normalize_text,
    offer_id_for,
    site_key,
)
from indijobhunter.domain.items import OfferCandidate
from indijobhunter.memory import SeenOffer

NOW = datetime(2026, 10, 20, 12, 0, tzinfo=UTC)

FREE_WORK_API_URL = (
    "https://www.free-work.com/fr/tech-it/scrum-master/job-mission/scrum-master-1406"
)
FREE_WORK_NESTED_URL = (
    "https://www.free-work.com/fr/tech-it/job-mission/scrum-master/scrum-master-1406"
    "?utm_medium=social"
)


def _candidate(
    source: str = "free_work",
    native_id: str = "1406",
    url: str | None = FREE_WORK_API_URL,
) -> OfferCandidate:
    return OfferCandidate(
        candidate_id=f"{source}:{native_id}",
        source=source,
        native_id=native_id,
        url=url,
        published_at=NOW,
        title="Scrum Master",
        text="",
    )


def _seen(title_norm: str, client_norm: str | None, offer_id: str = "o1") -> SeenOffer:
    return SeenOffer(
        offer_id=offer_id,
        keys=[f"native:x:{offer_id}"],
        title_norm=title_norm,
        client_norm=client_norm,
        sources=["free_work"],
        urls=[],
        first_seen_at=NOW,
        last_seen_at=NOW,
        excluded_under=None,
    )


def test_canonical_url_strips_tracking():
    url = "https://WWW.Example.com/a/?utm_source=x&b=2&a=1#frag"
    assert canonical_url(url) == "https://example.com/a?a=1&b=2"


def test_free_work_link_variants_share_key():
    assert site_key(FREE_WORK_API_URL) == "site:freework:scrum-master-1406"
    assert site_key(FREE_WORK_NESTED_URL) == "site:freework:scrum-master-1406"


def test_linkedin_tracking_variants_share_key():
    comm = "https://www.linkedin.com/comm/jobs/view/4012345678/?trackingId=abc&refId=x"
    slug = "https://www.linkedin.com/jobs/view/ai-engineer-at-acme-4012345678?trk=public_jobs"
    assert site_key(comm) == "site:linkedin:4012345678"
    assert site_key(slug) == "site:linkedin:4012345678"


def test_site_key_is_none_for_other_sites():
    assert site_key("https://example.com/jobs/view/123") is None


def test_dedup_keys_order_and_offer_id_stable():
    from_api = _candidate(url=FREE_WORK_API_URL)
    from_other = _candidate(source="other_source", native_id="9", url=FREE_WORK_NESTED_URL)
    keys = dedup_keys(from_api)
    assert keys[0] == "site:freework:scrum-master-1406"
    assert keys[1].startswith("url:")
    assert keys[-1] == "native:free_work:1406"
    assert offer_id_for(from_api) == offer_id_for(from_other)


def test_native_key_is_the_last_dedup_key():
    candidate = _candidate(source="other_source", native_id="m1", url=FREE_WORK_API_URL)
    assert native_key(candidate) == "native:other_source:m1"
    assert dedup_keys(candidate)[-1] == native_key(candidate)


def test_dedup_keys_without_url_or_site_key_has_no_duplicates():
    assert dedup_keys(_candidate(url=None)) == ["native:free_work:1406"]
    other = _candidate(url="https://example.com/job/1/")
    assert dedup_keys(other) == ["url:https://example.com/job/1", "native:free_work:1406"]


def test_normalize_text():
    assert normalize_text("Développeur IA (H/F) — Agents LLM") == "developpeur ia agents llm"


def test_normalize_text_gender_variants_and_empty():
    assert normalize_text("Lead Dev f/h") == "lead dev"
    assert normalize_text("Lead Dev (F/H)") == "lead dev"
    assert normalize_text("Lead Dev H/F/X") == "lead dev"
    assert normalize_text(None) is None
    assert normalize_text("") is None
    assert normalize_text("  (H/F) ! ") is None


def test_fuzzy_requires_client_on_both_sides():
    title = normalize_text("Ingénieur IA - Agents LangGraph")
    assert title is not None
    assert fuzzy_find(title, "ACME Conseil", [_seen(title, None)], 90) is None
    assert fuzzy_find(title, None, [_seen(title, "acme conseil")], 90) is None
    assert fuzzy_find(title, "", [_seen(title, "acme conseil")], 90) is None


def test_fuzzy_matches_same_mission():
    pool = [
        _seen("ingenieur ia agents langgraph", "acme conseil", "same"),
        _seen("chef de projet erp", "acme conseil", "other"),
    ]
    found = fuzzy_find("Ingénieur IA - Agents LangGraph", "ACME Conseil", pool, 90)
    assert found is not None
    offer, similarity = found
    assert offer.offer_id == "same"
    assert similarity >= 90


def test_fuzzy_rejects_different_client():
    pool = [_seen("ingenieur ia agents langgraph", "acme conseil")]
    assert fuzzy_find("Ingénieur IA - Agents LangGraph", "Globex", pool, 90) is None


def test_fuzzy_returns_best_match_by_weakest_similarity():
    pool = [
        _seen("ingenieur ia agents langgraph", "acme consulting", "weaker"),
        _seen("ingenieur ia agents langgraph", "acme conseil", "best"),
    ]
    found = fuzzy_find("Ingénieur IA - Agents LangGraph", "ACME Conseil", pool, 80)
    assert found is not None
    assert found[0].offer_id == "best"


@pytest.mark.parametrize(
    ("title", "seen_title"),
    [
        ("Développeur Python", "Développeur Python Django Senior"),
        ("Data Engineer", "Data Engineer GCP BigQuery"),
    ],
)
def test_fuzzy_does_not_merge_a_title_that_is_a_subset_of_the_other(title, seen_title):
    # Same client (e.g. an ESN posting many missions), one title's words included in the other.
    pool = [_seen(normalize_text(seen_title) or "", "acme conseil")]
    assert fuzzy_find(title, "ACME Conseil", pool, 90) is None
    reverse = [_seen(normalize_text(title) or "", "acme conseil")]
    assert fuzzy_find(seen_title, "ACME Conseil", reverse, 90) is None


def test_fuzzy_ignores_word_order_in_titles():
    pool = [_seen("agents langgraph ingenieur ia", "acme conseil", "same")]
    found = fuzzy_find("Ingénieur IA - Agents LangGraph", "ACME Conseil", pool, 90)
    assert found is not None
    assert found[0].offer_id == "same"


def test_fuzzy_merges_offers_whatever_their_source():
    # An aggregator lists one mission twice: posted on it, and taken from another site.
    pool = [_seen("ingenieur ia agents langgraph", "acme conseil")]
    title = "Ingénieur IA - Agents LangGraph"
    assert fuzzy_find(title, "ACME Conseil", pool, 90) is not None
