"""What every source shares (`sources/base.py`): building the configured sources from the
settings, and the search scope taken from the profile."""

from typing import ClassVar

import pytest
from pydantic import Field

from indijobhunter.config.errors import ConfigError
from indijobhunter.config.profile import HomeArea, Profile
from indijobhunter.domain.items import ContractType, RemotePolicy
from indijobhunter.sources.base import (
    BaseSource,
    FetchResult,
    SearchArea,
    SearchScope,
    SourceOptions,
    SourceSpec,
    build_sources,
    number_options,
)


class ClosableOptions(SourceOptions):
    size: int = Field(default=1, ge=1)


class ClosableSource(BaseSource):
    """A registered source class that records whether it was closed (not `fakes.FakeSource`,
    which returns given items)."""

    name = "fake"
    built: ClassVar[list["ClosableSource"]] = []  # every one built, to check which were closed

    def __init__(self, options: ClosableOptions) -> None:
        self.options = options
        self.closed = False
        ClosableSource.built.append(self)

    def fetch_offers(self, request):
        return FetchResult(items=[], new_cursor=None)

    def close(self) -> None:
        self.closed = True


def _registry() -> dict[str, SourceSpec]:
    return {"fake": SourceSpec("fake", ClosableOptions, ClosableSource)}


def test_build_sources_reports_all_errors():
    with pytest.raises(ConfigError) as exc_info:
        build_sources({"fake": {"enabled": True, "bogus": 1}, "nope": {}}, registry=_registry())
    assert {i.field for i in exc_info.value.issues} == {"sources.fake.bogus", "sources.nope"}


def test_sources_built_before_an_error_are_closed():
    ClosableSource.built.clear()
    with pytest.raises(ConfigError):
        build_sources({"fake": {}, "nope": {}}, registry=_registry())
    assert [source.closed for source in ClosableSource.built] == [True]


def test_invalid_option_value_names_field():
    with pytest.raises(ConfigError) as exc_info:
        build_sources({"fake": {"size": 0}}, registry=_registry())
    assert [i.field for i in exc_info.value.issues] == ["sources.fake.size"]


def test_only_filter_and_disabled():
    registry = _registry()
    assert [s.name for s in build_sources({"fake": {}}, registry=registry)] == ["fake"]
    assert build_sources({"fake": {"enabled": False}}, registry=registry) == []
    assert build_sources({"fake": {}}, only=["other"], registry=registry) == []
    assert len(build_sources({"fake": {}}, only=["fake"], registry=registry)) == 1


def test_build_sources_builds_the_registered_sources_by_default():
    sources = build_sources({"free_work": {"max_pages": 1}})
    names = [source.name for source in sources]
    for source in sources:
        source.close()
    assert names == ["free_work"]


def test_scope_from_profile_takes_contracts_and_countries(profile: Profile):
    profile = profile.model_copy(
        update={"contract_types": [ContractType.FREELANCE, ContractType.FIXED_TERM]}
    )
    profile.work_mode.countries = ["FR", "150"]
    scope = SearchScope.from_profile(profile)
    assert scope.contract_types == (ContractType.FREELANCE, ContractType.FIXED_TERM)
    assert scope.countries == ("FR", "150")


def test_a_profile_refusing_full_remote_is_searched_in_its_home_city_country(profile: Profile):
    hybrid_near_lyon = profile.work_mode.model_copy(
        update={
            "accepted": [RemotePolicy.HYBRID],
            "countries": ["GB", "150"],
            "home_area": HomeArea(city_id=2996944, radius_km=30),  # Lyon
        }
    )
    scope = SearchScope.from_profile(profile.model_copy(update={"work_mode": hybrid_near_lyon}))
    assert scope.countries == ("FR",)
    # Its home area too, for the sources that keep only a search's first results.
    assert scope.home_area == SearchArea(city_id=2996944, city="Lyon", country="FR", radius_km=30)


def test_a_profile_accepting_full_remote_is_searched_in_its_countries_only(profile: Profile):
    remote_or_near_lyon = profile.work_mode.model_copy(
        update={
            "accepted": [RemotePolicy.FULL_REMOTE, RemotePolicy.HYBRID],
            "countries": ["GB", "150"],
            "home_area": HomeArea(city_id=2996944, radius_km=30),
        }
    )
    scope = SearchScope.from_profile(profile.model_copy(update={"work_mode": remote_or_near_lyon}))
    assert scope.countries == ("GB", "150")
    assert scope.home_area is None  # a remote offer may be anywhere in them


class _UnboundedOptions(SourceOptions):
    pages: int = Field(default=3, ge=1)


def test_an_option_without_an_upper_bound_is_refused():
    # A click in the interface would size a run without a limit.
    with pytest.raises(TypeError, match="pages"):
        number_options(_UnboundedOptions)
