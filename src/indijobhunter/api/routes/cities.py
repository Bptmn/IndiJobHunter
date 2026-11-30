"""Cities, for the home area of hybrid and onsite work: the search the interface offers as one types
a city's name, and a city by its id, whose name the Search criteria page shows.

Both read the city table bundled with the package (`domain/cities.py`, GeoNames' cities of 15,000
people or more): nothing leaves the server.
"""

from typing import Annotated

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field

from indijobhunter.api.models import NOT_FOUND
from indijobhunter.domain.cities import City, city_by_id, search_cities

router = APIRouter(tags=["cities"])

# The choices shown as one types: a few, the best first.
MAX_CITIES_FOUND = 8
# A city's longest name is under 100 characters: a longer query finds nothing.
MAX_QUERY_CHARS = 100


class CityInfo(BaseModel):
    """A city a home area can be around."""

    id: int = Field(description="GeoNames' id of the city, the home area's `city_id`.")
    name: str
    region: str = Field(description="Its first-level region, empty when unknown.")
    country: str = Field(description='ISO 3166-1 alpha-2 code of its country ("FR").')

    @classmethod
    def of(cls, city: City) -> "CityInfo":
        return cls(id=city.id, name=city.name, region=city.region, country=city.country)


@router.get("/cities", response_model=list[CityInfo])
def find_cities(
    query: Annotated[str, Query(max_length=MAX_QUERY_CHARS)],
) -> list[CityInfo]:
    """The cities whose name, in any language, starts with `query`: a name matched whole first,
    then the most populous."""
    return [CityInfo.of(city) for city in search_cities(query, MAX_CITIES_FOUND)]


@router.get("/cities/{city_id}", response_model=CityInfo, responses=NOT_FOUND)
def read_city(city_id: int) -> CityInfo:
    """The city of GeoNames' id `city_id`; `404` for an id the table does not hold."""
    city = city_by_id(city_id)
    if city is None:
        raise HTTPException(404, f"no city {city_id}")
    return CityInfo.of(city)
