from pathlib import Path

import pytest
from pydantic import ValidationError

from indijobhunter.analysis.title_filter import matched_title_exclusion
from indijobhunter.config.profile import Profile, load_profile

EXAMPLE_PROFILE = Path(__file__).parent.parent / "profiles" / "example.profile.yaml"
TERMS = ["Sécurité", ".NET", "Test", "QA", "Developpeur JAVA", "Tech Lead"]


@pytest.mark.parametrize(
    ("title", "expected"),
    [
        ("Ingénieur SECURITE réseau", "Sécurité"),  # case and accents are ignored
        ("Développeur ASP.NET Core", ".NET"),  # a non-alphanumeric edge needs no word boundary
        ("Développeur .Net / Angular", ".NET"),
        ("Test & recette", "Test"),
        ("QA Engineer", "QA"),
        ("Développeur Java - Spring Boot", "Developpeur JAVA"),
        ("Tech  Lead Python", "Tech Lead"),  # words of a phrase may be split by any whitespace
    ],
)
def test_matches_whole_words_ignoring_case_and_accents(title: str, expected: str) -> None:
    assert matched_title_exclusion(title, TERMS) == expected


@pytest.mark.parametrize(
    "title",
    [
        "Testeur automatisation",  # "Test" is a whole word, not a prefix
        "Développeur JavaScript",  # "Developpeur JAVA" does not match a longer word
        "Développeur RECAT -java-IA",  # the phrase needs "développeur java" side by side
        "AQA analyst",  # "QA" inside a longer word
        "Lead Automation",  # "Tech Lead" needs both words
    ],
)
def test_does_not_match_inside_longer_words(title: str) -> None:
    assert matched_title_exclusion(title, TERMS) is None


def test_no_terms_never_matches() -> None:
    assert matched_title_exclusion("QA Engineer", []) is None


@pytest.fixture
def profile_data() -> dict:
    return load_profile(EXAMPLE_PROFILE).model_dump()


def test_profile_rejects_blank_terms(profile_data: dict) -> None:
    with pytest.raises(ValidationError, match="blank"):
        Profile.model_validate({**profile_data, "title_exclusions": ["QA", "  "]})


def test_profile_strips_terms(profile_data: dict) -> None:
    profile = Profile.model_validate({**profile_data, "title_exclusions": [" QA "]})
    assert profile.title_exclusions == ["QA"]


def test_profile_contract_types_default_to_freelance_and_reject_unknown_values(
    profile_data: dict,
) -> None:
    assert Profile.model_validate(profile_data).contract_types == ["freelance"]
    with pytest.raises(ValidationError):
        Profile.model_validate({**profile_data, "contract_types": ["volunteer"]})
    with pytest.raises(ValidationError):
        Profile.model_validate({**profile_data, "contract_types": []})
