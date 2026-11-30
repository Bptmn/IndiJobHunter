"""The city table and how an offer's place is read in it (`domain/cities.py`)."""

import pytest

from indijobhunter.domain.cities import (
    City,
    area_reaches,
    city_by_id,
    country_named_in,
    distance_km,
    locate_cities,
    search_cities,
)

PARIS = 2988507


def _city(name: str, country: str) -> City:
    return locate_cities(name, country, None)[0]


def test_a_city_is_found_by_its_id():
    paris = city_by_id(PARIS)
    assert paris is not None
    assert (paris.name, paris.region, paris.country) == ("Paris", "Île-de-France", "FR")
    assert city_by_id(1) is None


def test_the_search_finds_a_city_by_the_start_of_any_of_its_names():
    assert [city.name for city in search_cities("Lyo", 1)] == ["Lyon"]
    # Its French name, accents and case ignored.
    assert search_cities("varsovie", 1)[0].name == "Warsaw"
    # The whole name first, then the most populous: two Saint-Denis lead "Saint-Denis".
    assert {(c.name, c.country) for c in search_cities("Saint-Denis", 2)} == {
        ("Saint-Denis", "FR"),
        ("Saint-Denis", "RE"),
    }
    assert search_cities("  ") == []


def test_a_city_section_is_no_city_of_the_table():
    # GeoNames' arrondissements ("Lyon 03") would fill the search and read "Passy" as Paris'.
    assert not any(city.name.startswith("Lyon 0") for city in search_cities("Lyon"))
    assert all(city.region != "Île-de-France" for city in locate_cities("Passy", None, None))


@pytest.mark.parametrize(
    ("place", "country", "names"),
    [
        ("Puteaux", None, ["Puteaux"]),
        ("93100 Montreuil, France", None, ["Montreuil"]),  # a postal code before the name
        ("Paris, Île-de-France, France (Hybrid)", None, ["Paris"]),
        ("Nanterre (92)", None, ["Nanterre"]),
        ("Nantes et périphérie", None, ["Nantes"]),  # LinkedIn's French cards
        ("Ville de Paris", None, ["Paris"]),
        ("Greater Lyon Area", None, ["Lyon"]),
        ("Varsovie, Pologne", None, ["Warsaw"]),
        ("St-Ouen", "FR", ["Saint-Ouen"]),
        ("Paris 15e", None, ["Paris"]),  # an arrondissement
        ("2e arrondissement de Lyon", None, ["Lyon"]),
        ("Paris, Lyon", None, ["Paris", "Lyon"]),  # a job with two offices
        ("Paris / Lyon", "FR", ["Paris", "Lyon"]),
        ("Luxembourg, Luxembourg", None, ["Luxembourg"]),  # a city named as its country
        ("Monaco", None, ["Monaco"]),
        ("Genève, GE", None, ["Geneva"]),  # GE, the canton, is no country
        ("Paris", "150", ["Paris"]),  # a region is no country to look in
        ("Île-de-France", "FR", []),  # a region places no city
        ("France", None, []),
        ("en province", None, []),
        ("", None, []),
        (None, None, []),
    ],
)
def test_an_offer_place_is_read_as_its_cities(place, country, names):
    assert [city.name for city in locate_cities(place, country, "FR")] == names


def test_a_name_several_cities_share_is_read_in_the_offer_country_else_the_home_one():
    [near_paris] = locate_cities("Saint-Denis", None, "FR")
    assert near_paris.region == "Île-de-France"
    # The offer's own country wins over the home's.
    [in_reunion] = locate_cities("Saint-Denis", "RE", "FR")
    assert in_reunion.country == "RE"
    # A city of that name in another country than the offer's is not the offer's.
    assert locate_cities("Paris", "DE", "FR") == []


def test_a_country_named_in_a_place():
    assert country_named_in("Lyon, France") == "FR"
    assert country_named_in("London, England, United Kingdom") == "GB"
    assert country_named_in("Europe") is None  # a region is no country
    assert country_named_in("Austin, TX") is None  # nor a state's code
    assert country_named_in("Leeds, UK") == "GB"
    assert country_named_in(None) is None


def test_an_area_reaches_a_neighbour_country_across_its_border():
    annecy = _city("Annecy", "FR")
    assert area_reaches(annecy, 40, "CH")  # Geneva, 33 km
    assert not area_reaches(annecy, 20, "CH")
    assert area_reaches(annecy, 5, "FR")  # the home's own country always
    assert not area_reaches(_city("Paris", "FR"), 30, "DE")


def test_the_distance_between_two_cities():
    paris, lyon = _city("Paris", "FR"), _city("Lyon", "FR")
    assert round(distance_km(paris, lyon)) == 393
    assert distance_km(paris, paris) == 0
