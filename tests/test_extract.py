from datetime import UTC, datetime
from typing import Any

from fakes import ScriptedLLM
from langchain_core.messages import BaseMessage
from pydantic import BaseModel

from indijobhunter.analysis.extract import (
    MAX_ANALYSED_TEXT_CHARS,
    extract_offer,
    facts_for_prompt,
    keep_quoted_remote_regions,
    keep_quoted_time_zone,
    merge_facts,
    read_place_of_work_as_hybrid,
)
from indijobhunter.analysis.work_mode import evaluate_work_mode
from indijobhunter.config.profile import WorkModePolicy
from indijobhunter.domain.items import (
    ApplicationQuestion,
    ContractType,
    ExtractedOffer,
    MissionDuration,
    OfferCandidate,
    RemotePolicy,
    SourceFacts,
    TimeZoneRequirement,
    WorkMode,
)
from indijobhunter.domain.results import WorkModeStatus


def _candidate(**facts: Any) -> OfferCandidate:
    return OfferCandidate(
        candidate_id="free_work:1",
        source="free_work",
        native_id="1",
        url="https://example.com/o/1",
        published_at=datetime(2026, 10, 1, tzinfo=UTC),
        title="Python engineer",
        text="Some text",
        facts=SourceFacts(**facts),
    )


def _llm(extracted: ExtractedOffer) -> ScriptedLLM:
    def handler(schema: type[BaseModel], messages: list[BaseMessage]) -> BaseModel:
        return extracted

    return ScriptedLLM({"extract": handler})


def _offer(policy: RemotePolicy = RemotePolicy.UNKNOWN, **kwargs: Any) -> ExtractedOffer:
    work_mode = kwargs.pop("work_mode", WorkMode(remote_policy=policy))
    return ExtractedOffer(work_mode=work_mode, **kwargs)


def test_source_facts_win() -> None:
    llm = _llm(_offer(RemotePolicy.UNKNOWN, stack=["Python"]))
    candidate = _candidate(
        remote_policy=RemotePolicy.FULL_REMOTE,
        daily_rate_max=700,
        company="ACME Conseil",
        skills=["Python", "LangGraph"],
    )
    offer, cost = extract_offer(candidate, llm, {"offer_id": "o1"})
    assert offer.work_mode.remote_policy == RemotePolicy.FULL_REMOTE
    assert offer.daily_rate_max == 700
    assert offer.daily_rate_min is None
    assert offer.client == "ACME Conseil"
    assert offer.stack == ["Python", "LangGraph"]
    assert cost.step == "extract"
    assert llm.calls == [("extract", {"offer_id": "o1"})]


def test_a_very_long_offer_is_read_up_to_the_bound() -> None:
    # Third-party text of any length: cut, so it never costs many times a normal offer.
    long_text = "Python mission. " + "x" * (2 * MAX_ANALYSED_TEXT_CHARS) + " Rate at the end."
    candidate = _candidate().model_copy(update={"text": long_text})
    llm = _llm(_offer())
    extract_offer(candidate, llm, {})
    human = str(llm.calls_messages[0][-1].content)
    assert "Python mission." in human
    assert "Rate at the end." not in human
    assert len(human) < MAX_ANALYSED_TEXT_CHARS + 2_000


def test_source_facts_override_llm_values() -> None:
    llm_offer = _offer(RemotePolicy.ONSITE, client="Wrong", daily_rate_min=100, daily_rate_max=200)
    merged = merge_facts(
        llm_offer,
        _candidate(
            remote_policy=RemotePolicy.HYBRID,
            daily_rate_min=500,
            daily_rate_max=600,
            company="ACME",
        ),
    )
    assert merged.work_mode.remote_policy == RemotePolicy.HYBRID
    assert (merged.daily_rate_min, merged.daily_rate_max) == (500, 600)
    assert merged.client == "ACME"


def test_source_rates_keep_the_source_currency() -> None:
    merged = merge_facts(
        _offer(hourly_rate_min=20, hourly_rate_max=30, hourly_rate_currency="EUR"),
        _candidate(currency="USD", hourly_rate_min=60, hourly_rate_max=80),
    )
    assert (merged.hourly_rate_min, merged.hourly_rate_max) == (60, 80)
    assert merged.hourly_rate_currency == "USD"
    gbp = merge_facts(_offer(), _candidate(currency="GBP", daily_rate_max=650))
    assert (gbp.daily_rate_max, gbp.daily_rate_currency) == (650, "GBP")
    euros = merge_facts(_offer(), _candidate(daily_rate_max=650))
    assert euros.daily_rate_currency == "EUR"


def test_a_rate_the_source_states_replaces_both_rates_of_the_text() -> None:
    merged = merge_facts(
        _offer(daily_rate_min=400, daily_rate_max=400, daily_rate_currency="USD"),
        _candidate(currency="USD", hourly_rate_min=80, hourly_rate_max=90),
    )
    assert (merged.daily_rate_min, merged.daily_rate_max, merged.daily_rate_currency) == (
        None,
        None,
        None,
    )
    assert (merged.hourly_rate_max, merged.hourly_rate_currency) == (90, "USD")


def test_a_rate_read_without_its_currency_takes_the_site_currency() -> None:
    merged = merge_facts(_offer(hourly_rate_min=60, hourly_rate_max=70), _candidate(currency="USD"))
    assert merged.hourly_rate_currency == "USD"
    assert merge_facts(_offer(hourly_rate_max=70), _candidate()).hourly_rate_currency is None


def test_a_budget_read_in_the_text_fills_what_the_source_leaves_out() -> None:
    merged = merge_facts(_offer(budget_min=1500, budget_max=2500), _candidate(currency="USD"))
    assert (merged.budget_min, merged.budget_max, merged.budget_currency) == (1500, 2500, "USD")
    in_euros = merge_facts(_offer(budget_max=2500, budget_currency="EUR"), _candidate())
    assert (in_euros.budget_max, in_euros.budget_currency) == (2500, "EUR")


def test_the_budget_the_source_states_prevails_over_the_text_s() -> None:
    merged = merge_facts(
        _offer(budget_min=8000, budget_max=10_000, budget_currency="EUR"),
        _candidate(currency="USD", budget_min=3000, budget_max=3000),
    )
    assert (merged.budget_min, merged.budget_max, merged.budget_currency) == (3000, 3000, "USD")


def test_a_monthly_pay_the_text_states_drops_the_budget_the_source_listed() -> None:
    # Upwork lists a job paid $2,500 a month as a fixed price of 2,500: the text tells the period.
    merged = merge_facts(
        _offer(monthly_pay_min=2500, monthly_pay_max=2500),
        _candidate(currency="USD", budget_min=2500, budget_max=2500),
    )
    assert (merged.budget_min, merged.budget_max, merged.budget_currency) == (None, None, None)
    assert (merged.monthly_pay_max, merged.monthly_pay_currency) == (2500, "USD")


def test_a_rate_the_source_states_replaces_the_monthly_pay_of_the_text() -> None:
    merged = merge_facts(
        _offer(monthly_pay_min=3000, monthly_pay_max=3000, monthly_pay_currency="USD"),
        _candidate(currency="USD", hourly_rate_min=40, hourly_rate_max=60),
    )
    assert (merged.monthly_pay_min, merged.monthly_pay_max, merged.monthly_pay_currency) == (
        None,
        None,
        None,
    )
    assert merged.hourly_rate_max == 60


def test_a_rate_the_source_states_sets_the_text_s_budget_aside() -> None:
    # "$500 for the first milestone" in an hourly job's text is no fixed price for the job.
    merged = merge_facts(
        _offer(budget_max=500, budget_currency="USD"),
        _candidate(currency="USD", hourly_rate_min=40, hourly_rate_max=60),
    )
    assert (merged.budget_min, merged.budget_max, merged.budget_currency) == (None, None, None)


def test_a_country_limit_read_in_the_text_survives_a_stated_full_remote() -> None:
    # Upwork states every job full remote; a "US only" its text states still excludes the job
    # for a user living in France.
    read = _offer(work_mode=WorkMode(remote_policy=RemotePolicy.UNKNOWN, remote_regions=["US"]))
    merged = merge_facts(read, _candidate(remote_policy=RemotePolicy.FULL_REMOTE))
    assert merged.work_mode.remote_policy == RemotePolicy.FULL_REMOTE
    assert merged.work_mode.remote_regions == ["US"]
    policy = WorkModePolicy(
        accepted=[RemotePolicy.FULL_REMOTE], countries=["FR", "150"], residence_country="FR"
    )
    verdict = evaluate_work_mode(merged.work_mode, policy)
    assert verdict.status == WorkModeStatus.EXCLUDED
    assert "remote_region_not_accepted" in verdict.reasons


def test_missing_facts_keep_llm_values() -> None:
    llm_offer = _offer(
        RemotePolicy.HYBRID,
        client="LLM Co",
        daily_rate_min=400,
        daily_rate_max=500,
        duration=MissionDuration.LONG,
        duration_months=12,
    )
    assert merge_facts(llm_offer, _candidate()) == llm_offer


def test_source_locality_replaces_the_place_the_text_names() -> None:
    # The text presents an intermediary's headquarters; the source's locality is the client's.
    merged = merge_facts(_offer(location_text="Washington, D.C."), _candidate(locality="Czechia"))
    assert merged.location_text == "Czechia"
    assert merge_facts(_offer(location_text="Lyon"), _candidate()).location_text == "Lyon"


def test_a_source_rate_is_in_euros_and_replaces_the_extracted_one() -> None:
    llm_offer = _offer(daily_rate_min=600, daily_rate_max=700, daily_rate_currency="GBP")
    merged = merge_facts(llm_offer, _candidate(daily_rate_max=650))
    assert (merged.daily_rate_min, merged.daily_rate_max) == (None, 650)
    assert merged.daily_rate_currency == "EUR"
    assert merge_facts(llm_offer, _candidate()).daily_rate_currency == "GBP"


def test_language_fills_only_when_missing() -> None:
    assert merge_facts(_offer(), _candidate(language="fr")).language == "fr"
    assert merge_facts(_offer(language="en"), _candidate(language="fr")).language == "en"


def test_skills_union_dedupes_in_order() -> None:
    merged = merge_facts(
        _offer(stack=["Python", "Docker"]), _candidate(skills=["docker", "Kubernetes"])
    )
    assert merged.stack == ["Python", "Docker", "Kubernetes"]


def test_source_contract_types_override_the_llm_reading() -> None:
    extracted = _offer(contract_types=[ContractType.PERMANENT])
    merged = merge_facts(
        extracted, _candidate(contract_types=[ContractType.FREELANCE, ContractType.FREELANCE])
    )
    assert merged.contract_types == [ContractType.FREELANCE]


def test_llm_contract_types_stay_when_the_source_gives_none() -> None:
    extracted = _offer(contract_types=[ContractType.FIXED_TERM])
    assert merge_facts(extracted, _candidate()).contract_types == [ContractType.FIXED_TERM]


def test_facts_for_prompt_leaves_empty_fields_out() -> None:
    assert facts_for_prompt(SourceFacts()) == "{}"
    text = facts_for_prompt(SourceFacts(company="ACME", extra={"employment_type_label": "Full"}))
    assert text == '{"company":"ACME","extra":{"employment_type_label":"Full"}}'


def test_facts_for_prompt_leaves_out_what_only_the_application_needs() -> None:
    facts = SourceFacts(
        company="ACME",
        apply_url="https://careers.example.com/1",
        application_questions=[ApplicationQuestion(text="Available?", choices=["Yes", "No"])],
    )
    assert facts_for_prompt(facts) == '{"company":"ACME"}'


def _candidate_with_text(
    text: str, *, title: str = "AI engineer", has_full_details: bool = True, **facts: Any
) -> OfferCandidate:
    return _candidate(**facts).model_copy(
        update={"title": title, "text": text, "has_full_details": has_full_details}
    )


def _placed(place: str) -> ExtractedOffer:
    return _offer(work_mode=WorkMode(remote_policy=RemotePolicy.UNKNOWN, place_of_work=place))


def test_a_place_of_work_the_text_sets_without_remote_is_hybrid() -> None:
    candidate = _candidate_with_text("**Localisation :** Nantes\nPython, LangGraph.")
    offer, _ = extract_offer(candidate, _llm(_placed("Localisation : Nantes")), {})
    assert offer.work_mode.remote_policy == RemotePolicy.HYBRID
    assert offer.work_mode.mode_from_place_of_work
    assert offer.work_mode.place_of_work == "Localisation : Nantes"


def test_a_quote_matches_whatever_its_case_accents_apostrophes_and_spaces() -> None:
    candidate = _candidate_with_text("Vous rejoindrez l\u2019équipe\u00a0basée à  Rennes.")
    offer = read_place_of_work_as_hybrid(
        _placed("vous rejoindrez l'equipe basee a Rennes"), candidate
    )
    assert offer.work_mode.remote_policy == RemotePolicy.HYBRID


def test_a_place_in_the_title_counts_as_the_offers_own_words() -> None:
    candidate = _candidate_with_text("Python, LangGraph.", title="Un architecte IA sur Nanterre")
    offer = read_place_of_work_as_hybrid(_placed("sur Nanterre"), candidate)
    assert offer.work_mode.remote_policy == RemotePolicy.HYBRID


def test_a_place_not_found_in_the_text_stays_unknown() -> None:
    # Quoted from the source's location, which sites state even for full-remote offers.
    candidate = _candidate_with_text("Python, LangGraph.", locality="Paris, Île-de-France, France")
    offer = read_place_of_work_as_hybrid(_placed("Paris, Île-de-France, France"), candidate)
    assert offer.work_mode.remote_policy == RemotePolicy.UNKNOWN


def test_a_listing_summary_sets_no_place_of_work() -> None:
    candidate = _candidate_with_text("Company: ACME\nLocation: Rennes", has_full_details=False)
    offer = read_place_of_work_as_hybrid(_placed("Location: Rennes"), candidate)
    assert offer.work_mode.remote_policy == RemotePolicy.UNKNOWN


def test_a_text_that_mentions_remote_work_keeps_its_own_reading() -> None:
    for text, place in (
        ("Lieu : Nantes (44) - Full TT accepté", "Lieu : Nantes"),
        ("Location: Munich. Remote friendly.", "Location: Munich"),
        ("Localisation : Rennes, 2 jours de télétravail", "Localisation : Rennes"),
        ("Localisation : Rennes, Teletravail possible", "Localisation : Rennes"),
        ("Lieu : Massy ou en distanciel", "Lieu : Massy"),
        ("Lieu : Massy, ou à distance", "Lieu : Massy"),
    ):
        offer = read_place_of_work_as_hybrid(_placed(place), _candidate_with_text(text))
        assert offer.work_mode.remote_policy == RemotePolicy.UNKNOWN, text


def test_a_remote_word_in_the_title_keeps_the_offers_own_reading() -> None:
    candidate = _candidate_with_text("Localisation : Nantes", title="Data engineer (remote)")
    offer = read_place_of_work_as_hybrid(_placed("Localisation : Nantes"), candidate)
    assert offer.work_mode.remote_policy == RemotePolicy.UNKNOWN


def test_a_bare_city_name_is_no_place_of_work() -> None:
    candidate = _candidate_with_text("Founded in Munich in 2019.")
    offer = read_place_of_work_as_hybrid(_placed("Munich"), candidate)
    assert offer.work_mode.remote_policy == RemotePolicy.UNKNOWN


def test_a_stated_work_mode_prevails_over_the_place_of_work() -> None:
    candidate = _candidate_with_text(
        "Localisation : Nantes", remote_policy=RemotePolicy.FULL_REMOTE
    )
    offer, _ = extract_offer(candidate, _llm(_placed("Localisation : Nantes")), {})
    assert offer.work_mode.remote_policy == RemotePolicy.FULL_REMOTE


def _hours(quote: str) -> ExtractedOffer:
    requirement = TimeZoneRequirement(utc_offset_min=-5, utc_offset_max=-5, quote=quote)
    return _offer(time_zone=requirement)


def test_a_time_zone_requirement_quoted_from_the_offer_is_kept() -> None:
    candidate = _candidate_with_text("Remote. You **must work** US Eastern hours.")
    offer, _ = extract_offer(candidate, _llm(_hours("must work US Eastern hours")), {})
    assert offer.time_zone is not None
    assert offer.time_zone.utc_offset_min == -5


def test_a_time_zone_requirement_the_offer_does_not_state_is_dropped() -> None:
    # It could exclude the offer: one the model made up never does.
    candidate = _candidate_with_text("Remote, US company.")
    assert keep_quoted_time_zone(_hours("US Eastern hours"), candidate).time_zone is None
    assert keep_quoted_time_zone(_hours(""), candidate).time_zone is None


def _limited_to(regions: list[str], quote: str | None) -> ExtractedOffer:
    work_mode = WorkMode(
        remote_policy=RemotePolicy.FULL_REMOTE, remote_regions=regions, remote_regions_quote=quote
    )
    return _offer(work_mode=work_mode)


def test_remote_regions_quoted_from_the_offer_are_kept() -> None:
    candidate = _candidate_with_text("**Location:** 100% Remote (Poland)\nContract: B2B")
    offer, _ = extract_offer(candidate, _llm(_limited_to(["PL"], "100% Remote (Poland)")), {})
    assert offer.work_mode.remote_regions == ["PL"]


def test_remote_regions_quoted_from_the_sources_facts_are_kept() -> None:
    # Himalayas states where candidates must live in a field of its own, not in the text.
    candidate = _candidate_with_text(
        "Fully remote role.", extra={"candidates_based_in": "Germany, Austria"}
    )
    offer = keep_quoted_remote_regions(_limited_to(["DE", "AT"], "Germany, Austria"), candidate)
    assert offer.work_mode.remote_regions == ["DE", "AT"]
    # A single word is enough there: the field states nothing else.
    offer = keep_quoted_remote_regions(_limited_to(["AT"], "Austria"), candidate)
    assert offer.work_mode.remote_regions == ["AT"]


def test_remote_regions_the_offer_does_not_state_are_dropped() -> None:
    # They could exclude the offer: a limit read from where the company is, never quoted, never
    # does.
    candidate = _candidate_with_text("Remote. We are a Warsaw-based studio.")
    for quote in ("Remote within Poland only", "", None):
        offer = keep_quoted_remote_regions(_limited_to(["PL"], quote), candidate)
        assert offer.work_mode.remote_regions == []
        assert offer.work_mode.remote_regions_quote is None


def test_a_single_word_of_the_text_is_no_quote_of_a_limit() -> None:
    # "US" is in "join us": a lone word of the text proves nothing.
    candidate = _candidate_with_text("Remote role. Our team in Austin would love you to join us.")
    assert (
        keep_quoted_remote_regions(_limited_to(["US"], "US"), candidate).work_mode.remote_regions
        == []
    )
    # Whole words only: "EU only" is not in "queue only".
    candidate = _candidate_with_text("Remote. Tickets arrive in a queue only once a day.")
    offer = keep_quoted_remote_regions(_limited_to(["150"], "EU only"), candidate)
    assert offer.work_mode.remote_regions == []


def test_the_sources_location_of_the_client_is_no_quote_of_a_limit() -> None:
    # The prompt says the source's locality or country alone is no limit: the code agrees.
    candidate = _candidate_with_text(
        "Fully remote role.",
        locality="Warsaw, Mazowieckie, Poland",
        country="PL",
        extra={"client_country": "Poland"},
    )
    for quote in ("Warsaw, Mazowieckie, Poland", "Poland"):
        offer = keep_quoted_remote_regions(_limited_to(["PL"], quote), candidate)
        assert offer.work_mode.remote_regions == [], quote
