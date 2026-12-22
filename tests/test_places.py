"""Places as codes: names read as codes, regions standing for their countries, one list shared
with the interface."""

import re
from pathlib import Path

import pytest

from indijobhunter.config.profile import parse_country_codes
from indijobhunter.domain.items import ExtractedOffer, SourceFacts
from indijobhunter.domain.places import (
    AMERICAS,
    ASIA,
    CONTINENT_COUNTRIES,
    COUNTRY_NAMES,
    EUROPE,
    WORLDWIDE,
    countries_in,
    limit_code,
    place_code,
    place_codes,
    place_name,
)

WEB_PLACES = Path(__file__).parent.parent / "web" / "src" / "lib" / "places.ts"


@pytest.mark.parametrize(
    ("written", "code"),
    [
        ("FR", "FR"),
        ("fr", "FR"),
        ("France", "FR"),
        ("Royaume-Uni", "GB"),
        ("UK", "GB"),
        ("EU", EUROPE),
        ("Europe", EUROPE),
        ("Worldwide", WORLDWIDE),
        ("001", WORLDWIDE),
        ("Turkey", "TR"),  # Upwork's name for Türkiye
        ("Atlantis", None),
    ],
)
def test_a_place_is_read_as_its_code(written, code):
    assert place_code(written) == code


def test_places_keep_their_order_without_repeats_or_unknown_names():
    assert place_codes(["Spain", "ES", "Mars", "Europe"]) == ["ES", EUROPE]


def test_a_region_stands_for_its_countries():
    assert "PL" in countries_in(EUROPE)
    assert "US" not in countries_in(EUROPE)
    assert countries_in(WORLDWIDE) == frozenset(COUNTRY_NAMES)
    assert countries_in("FR") == {"FR"}
    assert place_name(EUROPE) == "Europe"
    assert place_name("CZ") == "Czechia"


def test_the_extraction_s_place_names_are_read_as_codes():
    extracted = {
        "work_mode": {"remote_policy": "full_remote", "remote_regions": ["Europe", "France"]}
    }
    offer = ExtractedOffer.model_validate(extracted)
    assert offer.work_mode.remote_regions == [EUROPE, "FR"]
    assert offer.work_mode.country is None


def test_the_interface_offers_the_same_countries():
    source = WEB_PLACES.read_text("utf-8")
    listed = source[source.index("COUNTRY_CODES = [") : source.index("] as const")]
    assert set(re.findall(r'"([A-Z]{2})"', listed)) == set(COUNTRY_NAMES)


@pytest.mark.parametrize(
    ("written", "code"),
    [
        ("Americas", AMERICAS),
        ("asia", ASIA),
        ("019", AMERICAS),
        ("Europe", EUROPE),
        ("United States", "US"),
        ("Oceania", None),
    ],
)
def test_a_limit_on_candidates_reads_the_continents_too(written, code):
    assert limit_code(written) == code


def test_a_continent_stands_for_its_countries():
    assert {"US", "BR", "JM"} <= countries_in(AMERICAS)
    assert {"JP", "IN", "TR"} <= countries_in(ASIA)
    assert "FR" not in countries_in(AMERICAS) | countries_in(ASIA)
    assert place_name(AMERICAS) == "Americas"
    for countries in CONTINENT_COUNTRIES.values():
        assert countries <= set(COUNTRY_NAMES)


def test_a_profile_never_searches_a_continent():
    # No source could send it: a place to search stays a country, Europe or the world.
    assert place_code("Americas") is None
    with pytest.raises(ValueError, match="unknown country or region"):
        parse_country_codes(["Americas"])


def test_a_source_s_continent_is_kept_when_its_facts_are_read_again():
    # As the API reads a stored offer: the code stays, it is not a name to drop.
    assert SourceFacts.model_validate({"remote_regions": [AMERICAS, "US"]}).remote_regions == [
        AMERICAS,
        "US",
    ]


def test_the_extraction_s_remote_regions_stay_countries_europe_and_the_world():
    # Its schema names only those: a continent the model writes sets no limit.
    extracted = {"work_mode": {"remote_policy": "full_remote", "remote_regions": ["Asia", "US"]}}
    assert ExtractedOffer.model_validate(extracted).work_mode.remote_regions == ["US"]
