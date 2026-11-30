"""Deterministic work-mode filter: where the work happens, the only hard eliminatory rule on it.

An offer is excluded when its work mode (full remote, hybrid or onsite) is not one the profile
accepts, whatever the number of onsite days, or when the user cannot work there:

- a hybrid or onsite offer placed outside the profile's `home_area`: its place (the source's
  locality, else the place the extraction reads in the text) names cities of the table
  (`domain/cities.py`) all farther from the home city than the area's radius, or a country alone
  that the area does not reach. With no country in the offer nor in its place, a city abroad
  counts only in a country the area reaches: "Kent" may be the county, and "Bruxelles" for a home
  in Paris is kept as uncertain until the extraction reads its country;
- an offer that does not say it is remote, located in a country outside the profile's
  `countries`: the user would have to go there; for a profile that refuses full remote, such an
  offer is judged by the home area instead, as it can be worked only there;
- a remote offer reserved to residents of countries or regions that do not hold the profile's
  `residence_country`: the user works from where they live, whatever the countries searched.

Places are codes (`domain/places.py`), and a region stands for its countries: Europe holds the
European countries, the world every country. A remote offer open to Europe fits a user living in
France, one limited to Poland does not. A hybrid or onsite offer whose place resolves to no city
(a region, a small town, nothing) is kept as uncertain, as is an offer that states no work mode.
"""

from __future__ import annotations

from indijobhunter.config.profile import WorkModePolicy
from indijobhunter.domain.cities import (
    City,
    area_reaches,
    city_by_id,
    country_named_in,
    distance_km,
    locate_cities,
)
from indijobhunter.domain.items import RemotePolicy, WorkMode
from indijobhunter.domain.places import COUNTRY_NAMES, countries_in, place_name
from indijobhunter.domain.results import WorkModeStatus, WorkModeVerdict

WORK_MODE_NOT_ACCEPTED = "work_mode_not_accepted"
REMOTE_REGION_NOT_ACCEPTED = "remote_region_not_accepted"
COUNTRY_NOT_ACCEPTED = "country_not_accepted"
OUTSIDE_HOME_AREA = "outside_home_area"

_MODE_NAMES = {
    RemotePolicy.FULL_REMOTE: "Full remote",
    RemotePolicy.HYBRID: "Hybrid",
    RemotePolicy.ONSITE: "Onsite",
    RemotePolicy.UNKNOWN: "Work mode not stated",
}


def _countries_of(places: list[str]) -> frozenset[str]:
    return frozenset().union(*(countries_in(place) for place in places))


def _names(places: list[str]) -> str:
    return ", ".join(place_name(place) for place in places)


def _in_home_area(
    mode: RemotePolicy, work_mode: WorkMode, place: str | None, policy: WorkModePolicy
) -> WorkModeVerdict:
    """The verdict on a hybrid or onsite offer: inside the home area when its place names a city
    there (the nearest of the cities it names: a job with offices in Paris and Lyon fits either),
    outside it, or uncertain when its place gives no city."""
    area = policy.home_area
    home = city_by_id(area.city_id) if area else None
    if area is None or home is None:
        # A run checks the area is set (`runner.py`); a profile saved without it keeps the offer.
        return WorkModeVerdict(
            status=WorkModeStatus.KEPT, explanation=f"{_MODE_NAMES[mode]}, accepted."
        )
    around = f"{area.radius_km} km around {home.name}"
    stated = work_mode.country if work_mode.country in COUNTRY_NAMES else None
    country = stated or country_named_in(place)
    cities = locate_cities(place, work_mode.country, home.country)
    if country is None:
        # With no country known, a name the home's country lacks is read as a city abroad only
        # where the area reaches: "Kent" for a home in England is the county, not the town in
        # Washington, and an offer is never excluded on a namesake's distance.
        cities = [city for city in cities if area_reaches(home, area.radius_km, city.country)]
    if cities:
        nearest = min(cities, key=lambda city: distance_km(city, home))
        return _by_distance(mode, nearest, home, area.radius_km, around)
    if country and not area_reaches(home, area.radius_km, country):
        return WorkModeVerdict(
            status=WorkModeStatus.EXCLUDED,
            reasons=[OUTSIDE_HOME_AREA],
            explanation=f"{_MODE_NAMES[mode]}, in {place_name(country)}: outside {around}.",
        )
    return WorkModeVerdict(
        status=WorkModeStatus.UNCERTAIN,
        missing=["place"],
        explanation=f"{_MODE_NAMES[mode]}, its place is not precise enough to check: kept.",
    )


def _by_distance(
    mode: RemotePolicy, city: City, home: City, radius_km: int, around: str
) -> WorkModeVerdict:
    distance = round(distance_km(city, home))
    where = f"{_MODE_NAMES[mode]}, in {city.name} ({distance} km from {home.name})"
    if distance > radius_km:
        return WorkModeVerdict(
            status=WorkModeStatus.EXCLUDED,
            reasons=[OUTSIDE_HOME_AREA],
            explanation=f"{where}: outside {around}.",
        )
    return WorkModeVerdict(status=WorkModeStatus.KEPT, explanation=f"{where}, accepted.")


def evaluate_work_mode(
    work_mode: WorkMode, policy: WorkModePolicy, place: str | None = None
) -> WorkModeVerdict:
    """Apply the eliminatory work-mode and place rules of ``policy`` to an offer's work mode and
    to its place as written (``place``: the source's locality, else the text's)."""
    mode = work_mode.remote_policy
    if mode != RemotePolicy.UNKNOWN and mode not in policy.accepted:
        accepted = ", ".join(_MODE_NAMES[m] for m in policy.accepted)
        return WorkModeVerdict(
            status=WorkModeStatus.EXCLUDED,
            reasons=[WORK_MODE_NOT_ACCEPTED],
            explanation=f"{_MODE_NAMES[mode]}: not an accepted work mode ({accepted}).",
        )
    if mode == RemotePolicy.FULL_REMOTE:
        regions = work_mode.remote_regions
        if regions and policy.residence_country not in _countries_of(regions):
            return WorkModeVerdict(
                status=WorkModeStatus.EXCLUDED,
                reasons=[REMOTE_REGION_NOT_ACCEPTED],
                explanation=(
                    f"Full remote, for residents of {_names(regions)}: "
                    f"you live in {place_name(policy.residence_country)}."
                ),
            )
        return WorkModeVerdict(status=WorkModeStatus.KEPT, explanation="Full remote, accepted.")
    if mode in (RemotePolicy.HYBRID, RemotePolicy.ONSITE):
        return _in_home_area(mode, work_mode, place, policy)
    if not policy.accepts_remote:
        # Remote refused: an offer that states no mode can be worked only within the area.
        verdict = _in_home_area(mode, work_mode, place, policy)
        if verdict.status == WorkModeStatus.EXCLUDED:
            return verdict
    elif work_mode.country and not countries_in(work_mode.country) & _countries_of(
        policy.countries
    ):
        return WorkModeVerdict(
            status=WorkModeStatus.EXCLUDED,
            reasons=[COUNTRY_NOT_ACCEPTED],
            explanation=(
                f"{_MODE_NAMES[mode]}, in {place_name(work_mode.country)}: "
                f"outside the countries accepted ({_names(policy.countries)})."
            ),
        )
    return WorkModeVerdict(
        status=WorkModeStatus.UNCERTAIN,
        missing=["remote_policy"],
        explanation="Work mode not stated: kept.",
    )
