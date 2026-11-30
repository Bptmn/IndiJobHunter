import pytest

from indijobhunter.analysis.work_mode import evaluate_work_mode
from indijobhunter.config.profile import HomeArea, TimeZoneRange, WorkModePolicy
from indijobhunter.domain.items import RemotePolicy, WorkMode
from indijobhunter.domain.results import WorkModeStatus

FULL_REMOTE = RemotePolicy.FULL_REMOTE
HYBRID = RemotePolicy.HYBRID
ONSITE = RemotePolicy.ONSITE
UNKNOWN = RemotePolicy.UNKNOWN

KEPT = WorkModeStatus.KEPT
EXCLUDED = WorkModeStatus.EXCLUDED
UNCERTAIN = WorkModeStatus.UNCERTAIN

REMOTE_ONLY = WorkModePolicy(accepted=[FULL_REMOTE], countries=["001"], residence_country="FR")
REMOTE_OR_HYBRID = WorkModePolicy(
    accepted=[FULL_REMOTE, HYBRID], countries=["001"], residence_country="FR"
)
ANY_MODE = WorkModePolicy(
    accepted=[FULL_REMOTE, HYBRID, ONSITE], countries=["001"], residence_country="FR"
)


@pytest.mark.parametrize(
    ("policy", "mode", "status"),
    [
        (REMOTE_ONLY, FULL_REMOTE, KEPT),
        (REMOTE_ONLY, HYBRID, EXCLUDED),
        (REMOTE_ONLY, ONSITE, EXCLUDED),
        (REMOTE_OR_HYBRID, HYBRID, KEPT),
        (REMOTE_OR_HYBRID, ONSITE, EXCLUDED),
        (ANY_MODE, ONSITE, KEPT),
        # An offer that states no work mode is always kept: nothing to exclude it on.
        (REMOTE_ONLY, UNKNOWN, UNCERTAIN),
        (ANY_MODE, UNKNOWN, UNCERTAIN),
    ],
)
def test_the_mode_alone_decides(policy, mode, status):
    verdict = evaluate_work_mode(WorkMode(remote_policy=mode), policy)
    assert verdict.status == status
    if status == EXCLUDED:
        assert verdict.reasons == ["work_mode_not_accepted"]


def test_an_excluded_mode_names_the_accepted_ones():
    verdict = evaluate_work_mode(WorkMode(remote_policy=HYBRID), REMOTE_ONLY)
    assert verdict.explanation == "Hybrid: not an accepted work mode (Full remote)."


# Living in France, searching France and Europe: the case of an offer "100% remote (Poland)".
LIVES_IN_FRANCE = WorkModePolicy(
    accepted=[FULL_REMOTE], countries=["FR", "150"], residence_country="FR"
)


def _remote(*regions: str) -> WorkMode:
    return WorkMode(remote_policy=RemotePolicy.FULL_REMOTE, remote_regions=list(regions))


@pytest.mark.parametrize(
    ("regions", "status"),
    [
        ((), KEPT),  # the offer states no limit
        (("150",), KEPT),  # France is in Europe
        (("EU",), KEPT),  # a name, read as Europe's code
        (("FR",), KEPT),
        (("001",), KEPT),
        (("US",), EXCLUDED),
        (("CA", "150"), KEPT),  # one region holding the residence is enough
    ],
)
def test_remote_regions_against_the_country_of_residence(regions, status):
    verdict = evaluate_work_mode(_remote(*regions), LIVES_IN_FRANCE)
    assert verdict.status == status
    if status == EXCLUDED:
        assert verdict.reasons == ["remote_region_not_accepted"]


def test_a_remote_offer_for_residents_of_a_searched_country_excludes_a_user_living_elsewhere():
    # Europe is searched, yet the offer is for residents of Poland only and the user lives in
    # France: the countries searched never stand for the country of residence.
    verdict = evaluate_work_mode(_remote("PL"), LIVES_IN_FRANCE)
    assert verdict.status == EXCLUDED
    assert verdict.reasons == ["remote_region_not_accepted"]
    assert verdict.explanation == "Full remote, for residents of Poland: you live in France."


def test_the_residence_is_one_country_named_or_coded():
    policy = WorkModePolicy(accepted=[FULL_REMOTE], countries=["001"], residence_country="spain")
    assert policy.residence_country == "ES"
    assert evaluate_work_mode(_remote("ES"), policy).status == KEPT
    assert evaluate_work_mode(_remote("DE"), policy).status == EXCLUDED


@pytest.mark.parametrize("residence", ["150", "001", "Europe", "Atlantis"])
def test_a_region_or_an_unknown_place_is_no_residence(residence):
    with pytest.raises(ValueError, match="not a country"):
        WorkModePolicy(accepted=[FULL_REMOTE], countries=["FR"], residence_country=residence)


@pytest.mark.parametrize(
    ("mode", "country", "status"),
    [
        (UNKNOWN, "US", EXCLUDED),  # not said to be remote, and abroad: not workable
        (UNKNOWN, "FR", UNCERTAIN),
        (FULL_REMOTE, "US", KEPT),  # remote with no limit: the client's country does not matter
    ],
)
def test_an_offer_not_said_remote_must_be_in_one_of_the_countries(mode, country, status):
    in_france = WorkModePolicy(accepted=[FULL_REMOTE], countries=["FR"], residence_country="BE")
    verdict = evaluate_work_mode(WorkMode(remote_policy=mode, country=country), in_france)
    assert verdict.status == status
    if status == EXCLUDED:
        assert verdict.reasons == ["country_not_accepted"]


def test_an_unknown_country_is_refused():
    with pytest.raises(ValueError, match="unknown country or region"):
        WorkModePolicy(accepted=[HYBRID], countries=["Atlantis"], residence_country="FR")


# GeoNames' ids of the table (`domain/cities.py`).
PARIS, ANNECY = 2988507, 3037543


def _around(city_id: int, radius_km: int, countries: list[str] | None = None) -> WorkModePolicy:
    return WorkModePolicy(
        accepted=[FULL_REMOTE, HYBRID, ONSITE],
        countries=countries or ["FR"],
        residence_country="FR",
        home_area=HomeArea(city_id=city_id, radius_km=radius_km),
    )


@pytest.mark.parametrize(
    ("mode", "place", "country", "status"),
    [
        (HYBRID, "Puteaux", "FR", KEPT),  # 9 km from Paris
        (ONSITE, "92130 Issy-les-Moulineaux, France", None, KEPT),
        (HYBRID, "Greater Paris Metropolitan Region", None, KEPT),
        (HYBRID, "Saint-Denis", None, KEPT),  # the one near Paris, not La Réunion's
        (HYBRID, "Lyon, Auvergne-Rhône-Alpes, France (Hybrid)", None, EXCLUDED),
        (ONSITE, "London, England, United Kingdom", "GB", EXCLUDED),
        (HYBRID, None, "DE", EXCLUDED),  # a country alone, other than the home's
        (HYBRID, "Île-de-France", "FR", UNCERTAIN),  # a region places no city
        (HYBRID, "France", None, UNCERTAIN),  # the home's country alone
        (HYBRID, None, None, UNCERTAIN),
    ],
)
def test_a_hybrid_or_onsite_offer_must_be_in_the_home_area(mode, place, country, status):
    verdict = evaluate_work_mode(
        WorkMode(remote_policy=mode, country=country), _around(PARIS, 30), place
    )
    assert verdict.status == status
    if status == EXCLUDED:
        assert verdict.reasons == ["outside_home_area"]
    if status == UNCERTAIN:
        assert verdict.missing == ["place"]


def test_the_verdict_says_how_far_the_offer_is():
    lyon = evaluate_work_mode(WorkMode(remote_policy=HYBRID), _around(PARIS, 30), "Lyon, France")
    assert lyon.explanation == "Hybrid, in Lyon (393 km from Paris): outside 30 km around Paris."
    near = evaluate_work_mode(WorkMode(remote_policy=ONSITE), _around(PARIS, 30), "Puteaux")
    assert near.explanation == "Onsite, in Puteaux (9 km from Paris), accepted."


@pytest.mark.parametrize(
    ("place", "country", "status"),
    [
        ("Paris, Lyon", None, KEPT),  # one of its offices is within the area
        ("Paris / Lyon", "FR", KEPT),
        ("Paris, Marseille", None, EXCLUDED),
    ],
)
def test_an_offer_with_several_offices_is_judged_on_the_nearest(place, country, status):
    near_lyon = _around(2996944, 30)  # Lyon
    verdict = evaluate_work_mode(WorkMode(remote_policy=HYBRID, country=country), near_lyon, place)
    assert verdict.status == status


@pytest.mark.parametrize(
    ("place", "country", "status"),
    [
        (None, "CH", UNCERTAIN),  # the area reaches Switzerland: the place may be inside
        ("Suisse", None, UNCERTAIN),
        ("Genève, GE", None, KEPT),  # GE, the canton, is no country: Geneva, 33 km
        (None, "DE", EXCLUDED),  # the area does not reach Germany
    ],
)
def test_a_country_alone_excludes_only_when_the_area_does_not_reach_it(place, country, status):
    verdict = evaluate_work_mode(
        WorkMode(remote_policy=HYBRID, country=country), _around(ANNECY, 40), place
    )
    assert verdict.status == status


LONDON = 2643743


@pytest.mark.parametrize(
    ("home", "place", "status"),
    [
        # With no country known, a name the home's country lacks is no city abroad beyond the
        # area: the county, not a namesake across an ocean, whose distance would exclude.
        (LONDON, "Kent", UNCERTAIN),  # not Kent, Washington
        (LONDON, "Surrey", UNCERTAIN),  # not Surrey, British Columbia
        (PARIS, "London", UNCERTAIN),  # the extraction's country decides later
        (PARIS, "Saint-Denis", KEPT),  # the home's country first
        (ANNECY, "Genève", KEPT),  # a city abroad within the area's reach
    ],
)
def test_a_place_without_a_country_is_no_city_beyond_the_area_s_reach(home, place, status):
    verdict = evaluate_work_mode(WorkMode(remote_policy=HYBRID), _around(home, 40), place)
    assert verdict.status == status


def test_a_city_named_as_its_country_is_a_city():
    thionville = 2972811
    verdict = evaluate_work_mode(
        WorkMode(remote_policy=HYBRID, country="LU"),
        _around(thionville, 40),
        "Luxembourg, Luxembourg",
    )
    assert verdict.status == KEPT


def test_a_region_as_the_offer_country_does_not_exclude_it():
    # An extraction may give "EU" as the country, read as Europe's code.
    verdict = evaluate_work_mode(
        WorkMode(remote_policy=HYBRID, country="150"), _around(PARIS, 30), "Paris"
    )
    assert verdict.status == KEPT


def test_the_home_area_crosses_borders_the_countries_do_not():
    # Geneva is 33 km from Annecy: the area decides on site, not the countries searched.
    verdict = evaluate_work_mode(
        WorkMode(remote_policy=HYBRID, country="CH"), _around(ANNECY, 40, ["FR"]), "Genève"
    )
    assert verdict.status == KEPT


def test_a_home_area_has_a_radius_within_bounds():
    assert HomeArea(city_id=PARIS, radius_km=500).city_id == PARIS
    # A city the table no longer holds is read, for the run to refuse (`check_profile_for_a_run`).
    assert HomeArea(city_id=1, radius_km=30).city_id == 1
    with pytest.raises(ValueError):
        HomeArea(city_id=PARIS, radius_km=0)
    with pytest.raises(ValueError):
        HomeArea(city_id=PARIS, radius_km=501)


# Hybrid within 30 km of Paris, full remote refused: the countries are not this profile's.
HYBRID_NEAR_PARIS = WorkModePolicy(
    accepted=[HYBRID],
    countries=["GB", "150"],
    residence_country="FR",
    home_area=HomeArea(city_id=PARIS, radius_km=30),
)


@pytest.mark.parametrize(
    ("place", "country", "status", "reason"),
    [
        ("Lyon", None, EXCLUDED, "outside_home_area"),  # neither remote nor near: unworkable
        (None, "US", EXCLUDED, "outside_home_area"),  # a country alone, not the home city's
        ("Puteaux", None, UNCERTAIN, None),  # near: its mode is still not stated
        ("London, England, United Kingdom", "GB", EXCLUDED, "outside_home_area"),
        (None, None, UNCERTAIN, None),
    ],
)
def test_without_full_remote_an_offer_stating_no_mode_is_judged_by_the_home_area(
    place, country, status, reason
):
    verdict = evaluate_work_mode(
        WorkMode(remote_policy=UNKNOWN, country=country), HYBRID_NEAR_PARIS, place
    )
    assert verdict.status == status
    assert verdict.reasons == ([reason] if reason else [])


def test_without_full_remote_the_countries_and_time_zones_give_way_to_the_home_area():
    assert HYBRID_NEAR_PARIS.countries_searched() == ["FR"]
    with_hours = HYBRID_NEAR_PARIS.model_copy(
        update={"time_zones": TimeZoneRange(from_utc_offset=-1, to_utc_offset=3)}
    )
    assert with_hours.time_zones_checked() is None
    remote_too = with_hours.model_copy(update={"accepted": [FULL_REMOTE, HYBRID]})
    assert remote_too.countries_searched() == ["GB", "150"]
    assert remote_too.time_zones_checked() == with_hours.time_zones
