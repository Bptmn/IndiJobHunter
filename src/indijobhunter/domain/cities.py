"""Cities: the home area's city, and where a hybrid or onsite offer is, placed on a map offline.

The table, `cities.tsv.gz` beside this module, holds GeoNames' cities of 15,000 people or more
(CC BY 4.0, https://www.geonames.org), with their region, country, coordinates, population and the
other names Latin-script languages write them with ("Varsovie", "Köln"). It is built by
`scripts/build_city_table.py` and read once per process.

An offer's place is a site's free text: "Puteaux", "92130 Issy-les-Moulineaux, France", "Paris,
Île-de-France, France (Hybrid)", "Greater Lyon Area", "Nantes et périphérie". `locate_cities`
reads each part of it as a city's name, in the offer's country when it is known; a postal code, a
region or a country alone places no city. How often a place resolves, measured:
`docs/parameters.md`, "The city table".
"""

from __future__ import annotations

import bisect
import csv
import gzip
import io
import math
import re
from dataclasses import dataclass
from functools import cache
from pathlib import Path

from indijobhunter.domain.places import COUNTRY_NAMES, place_code
from indijobhunter.domain.text import fold_case_and_accents

TABLE = Path(__file__).with_name("cities.tsv.gz")
EARTH_RADIUS_KM = 6371.0

# What a site writes around a city's name (read folded): a work mode or a department number in
# parentheses, a postal code, an arrondissement ("Paris 15e", "2e arrondissement de Lyon"), a
# metropolitan area's words, LinkedIn's French "et périphérie" and "Ville de".
_AROUND_THE_NAME = re.compile(
    r"\([^)]*\)|\b\d{2,}\b|\b\d{1,2}(?:e|er|eme|ieme)\b|\barrondissement(?: de)?\b"
    r"|\bet peripherie\b|\band surroundings\b|^ville de\b|^greater\b"
    r"|\b(metropolitan )?(area|region)$|\bmetropole\b"
)
# The separators of a place's parts: "City, Region, Country", "City - Region", "City / City",
# and a label's colon ("Localisation : Lyon", the text's own words the extraction quotes).
_PARTS = re.compile(r",|/|\||;|:| - ")


@dataclass(frozen=True, slots=True)
class City:
    """A city of the table: GeoNames' id, its name, region and country code, where it is."""

    id: int
    name: str
    region: str
    country: str
    latitude: float
    longitude: float
    population: int


def _folded(name: str) -> str:
    """A name as the table is searched: case, accents, hyphens and apostrophes ignored, "St"
    read as "Saint" ("Saint-Ouen" matches "St Ouen")."""
    text = re.sub(r"['’`\-_.]", " ", fold_case_and_accents(name))
    text = re.sub(r"\bst\b", "saint", text)
    text = re.sub(r"\bste\b", "sainte", text)
    return " ".join(text.split())


@dataclass(frozen=True)
class _Table:
    by_id: dict[int, City]
    by_name: dict[str, tuple[City, ...]]  # folded name -> its cities, most populous first
    by_country: dict[str, tuple[City, ...]]  # country code -> its cities
    names: list[str]  # the folded names, sorted, for a search by the start of a name


@cache
def _table() -> _Table:
    text = gzip.decompress(TABLE.read_bytes()).decode("utf-8")
    by_id: dict[int, City] = {}
    by_name: dict[str, list[City]] = {}
    lines = (line for line in io.StringIO(text) if not line.startswith("#"))
    for row in csv.reader(lines, delimiter="\t", quoting=csv.QUOTE_NONE):
        city = City(
            id=int(row[0]),
            name=row[1],
            region=row[2],
            country=row[3],
            latitude=float(row[4]),
            longitude=float(row[5]),
            population=int(row[6] or 0),
        )
        by_id[city.id] = city
        names = {_folded(name) for name in [city.name, *row[7].split("|")] if name}
        for name in names:
            by_name.setdefault(name, []).append(city)
    ordered = {
        name: tuple(sorted(cities, key=lambda city: -city.population))
        for name, cities in by_name.items()
    }
    by_country: dict[str, list[City]] = {}
    for city in by_id.values():
        by_country.setdefault(city.country, []).append(city)
    return _Table(
        by_id=by_id,
        by_name=ordered,
        by_country={code: tuple(cities) for code, cities in by_country.items()},
        names=sorted(ordered),
    )


def city_by_id(city_id: int) -> City | None:
    """The city of GeoNames' id `city_id`, or None when the table has none."""
    return _table().by_id.get(city_id)


def search_cities(query: str, limit: int = 10) -> list[City]:
    """The cities whose name, in any language of the table, starts with `query`, for a choice as
    one types: a name matched whole first, then a city's own name before its other names, then
    the most populous."""
    start = _folded(query)
    if not start:
        return []
    table = _table()
    found: dict[int, City] = {}
    for name in table.names[bisect.bisect_left(table.names, start) :]:
        if not name.startswith(start):
            break
        for city in table.by_name[name]:
            found[city.id] = city

    def rank(city: City) -> tuple[bool, bool, int]:
        own = _folded(city.name)
        whole = own == start or (start in table.by_name and city in table.by_name[start])
        return (not whole, not own.startswith(start), -city.population)

    return sorted(found.values(), key=rank)[:limit]


def _country_named(text: str) -> str | None:
    """The country a part of a place names ("France", "United Kingdom", "UK"), or None. A bare
    two-letter code is none: it names a Swiss canton ("GE") or a US state ("CA") as often as a
    country, and a region (Europe, the world) is no country either."""
    stripped = text.strip(" ()")
    if len(stripped) <= 2 and stripped.casefold() != "uk":
        return None
    code = place_code(stripped)
    return code if code in COUNTRY_NAMES else None


def country_named_in(place: str | None) -> str | None:
    """The code of the country a place names in one of its parts ("Lyon, France" gives "FR"), the
    last one first, or None."""
    for part in reversed(_PARTS.split(place or "")):
        code = _country_named(re.sub(r"\([^)]*\)", " ", part))
        if code:
            return code
    return None


def locate_cities(place: str | None, country: str | None, home_country: str | None) -> list[City]:
    """The cities an offer's place names, in order, one for each part that names one ("Paris,
    Lyon", a job with two offices, gives both; "Lyon, Auvergne-Rhône-Alpes, France" gives Lyon);
    none when no part is a city of the table.

    A name several cities share is the most populous of those in the offer's country (`country`
    when it is a country, else one its place names), else of those in `home_country`
    ("Saint-Denis" with no country is the one near Paris for someone living in France, not La
    Réunion's), else of all. A part that names a country is a city only when a city of that name
    lies in that country ("Luxembourg, Luxembourg", "Monaco")."""
    if not place or not place.strip():
        return []
    table = _table()
    country = (country if country in COUNTRY_NAMES else None) or country_named_in(place)
    found: list[City] = []
    for part in _PARTS.split(place):
        name = _folded(_AROUND_THE_NAME.sub(" ", fold_case_and_accents(part).strip()))
        cities = list(table.by_name.get(name, ())) if name else []
        named_country = _country_named(name) if cities else None
        if named_country:
            cities = [city for city in cities if city.country == named_country]
        if country:
            cities = [city for city in cities if city.country == country]
        if not cities:
            continue  # no city, or none of that name in the offer's country
        near_home = [city for city in cities if city.country == home_country]
        city = (near_home if not country and near_home else cities)[0]
        if city not in found:
            found.append(city)
    return found


def area_reaches(home: City, radius_km: float, country: str) -> bool:
    """Whether the area of `radius_km` around `home` holds a city of the table in `country`: the
    home's own country always, a neighbour's when the area crosses its border (Geneva is 33 km
    from Annecy)."""
    if country == home.country:
        return True
    return any(
        distance_km(home, city) <= radius_km for city in _table().by_country.get(country, ())
    )


def distance_km(a: City, b: City) -> float:
    """The great-circle distance between two cities, in kilometres."""
    lat1, lon1, lat2, lon2 = map(math.radians, (a.latitude, a.longitude, b.latitude, b.longitude))
    h = (
        math.sin((lat2 - lat1) / 2) ** 2
        + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    )
    return 2 * EARTH_RADIUS_KM * math.asin(math.sqrt(h))
