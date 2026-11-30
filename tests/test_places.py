"""Places as codes: names read as codes, regions standing for their countries, one list shared
with the interface."""

import re
from pathlib import Path

import pytest

from indijobhunter.domain.items import ExtractedOffer
from indijobhunter.domain.places import (
    COUNTRY_NAMES,
    EUROPE,
    WORLDWIDE,
    countries_in,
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
