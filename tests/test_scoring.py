import pytest

from indijobhunter.analysis.criteria import SCORING_CRITERIA
from indijobhunter.analysis.scoring import (
    CriteriaRatingOutput,
    CriterionRating,
    build_score_result,
    compute_score,
)
from indijobhunter.domain.results import CriterionScore

CRITERIA_IDS = [criterion.id for criterion in SCORING_CRITERIA]


def _rating(criterion_id: str, rating: int) -> CriterionRating:
    return CriterionRating(criterion_id=criterion_id, rating=rating, explanation="because")


def test_every_offer_is_scored_on_the_same_criteria() -> None:
    assert CRITERIA_IDS == ["work_fit", "skills_fit", "role_fit", "clarity"]
    # What the profile excludes is no criterion: an offer that is not excluded earns nothing.
    output = CriteriaRatingOutput(ratings=[_rating("exclusions", 10)], justification="j")
    assert [c.criterion_id for c in build_score_result(output).criteria] == CRITERIA_IDS


def test_compute_score_weighted() -> None:
    scores = [
        CriterionScore(criterion_id="a", weight=5, rating=10, explanation=""),
        CriterionScore(criterion_id="b", weight=2, rating=5, explanation=""),
        CriterionScore(criterion_id="c", weight=1, rating=None, explanation=""),
    ]
    assert compute_score(scores) == round(100 * (50 + 10) / (10 * 7)) == 86


def test_compute_score_without_rated_criteria_is_zero() -> None:
    assert compute_score([]) == 0
    unrated = [CriterionScore(criterion_id="a", weight=3, rating=None, explanation="")]
    assert compute_score(unrated) == 0


def test_criterion_rating_rejects_out_of_range() -> None:
    for bad in (-1, 11):
        with pytest.raises(ValueError):
            _rating("a", bad)


def test_missing_and_unknown_criteria() -> None:
    output = CriteriaRatingOutput(
        ratings=[_rating("work_fit", 9), _rating("bogus", 10)],
        justification="Mostly an AI mission.",
    )
    result = build_score_result(output)
    by_id = {c.criterion_id: c for c in result.criteria}

    assert "bogus" not in by_id
    assert list(by_id) == CRITERIA_IDS
    assert by_id["work_fit"].rating == 9
    assert by_id["work_fit"].explanation == "because"
    assert by_id["skills_fit"].rating is None
    assert by_id["skills_fit"].explanation == "not rated"
    assert result.score == 90  # only the rated criterion counts
    assert result.justification == "Mostly an AI mission."
