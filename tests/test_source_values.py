"""How the sources read the values of a site's answer (`sources/values.py`)."""

from datetime import UTC, datetime

from indijobhunter.sources.values import (
    clean_text,
    iso_datetime,
    json_number,
    searched_keywords,
)


def test_the_values_sites_answer_are_read_the_same_way_by_every_source() -> None:
    assert [clean_text(v) for v in ("  Paris ", "  ", None, 3)] == ["Paris", None, None, None]
    assert [json_number(v) for v in (550, 550.5, True, "550", None)] == [
        550.0,
        550.5,
        None,
        None,
        None,
    ]
    assert iso_datetime("2026-10-21T15:30:00Z") == datetime(2026, 10, 21, 15, 30, tzinfo=UTC)
    assert iso_datetime("2026-10-21T15:30:00") == datetime(2026, 10, 21, 15, 30, tzinfo=UTC)
    assert iso_datetime("2026-10-21T17:30:00+02:00") == datetime(2026, 10, 21, 15, 30, tzinfo=UTC)
    assert searched_keywords([" IA ", "", "  ", "LLM"]) == ["IA", "LLM"]
