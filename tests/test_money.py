import pytest
from pydantic import ValidationError

from indijobhunter.domain.items import SourceFacts
from indijobhunter.domain.money import UNITS_PER_EURO, in_euros


def test_euros_are_kept_as_they_are() -> None:
    assert in_euros(500, "EUR") == 500
    assert in_euros(500, None) == 500  # no currency: euros


@pytest.mark.parametrize("currency", ["USD", "GBP", "usd", " gbp "])
def test_dollars_and_pounds_are_converted(currency: str) -> None:
    amount = in_euros(1000, currency)
    assert amount == pytest.approx(1000 / UNITS_PER_EURO[currency.strip().upper()])


def test_another_currency_is_not_converted() -> None:
    assert in_euros(1000, "CHF") is None


def test_a_source_states_its_currency_as_an_iso_code() -> None:
    assert SourceFacts(currency=" usd ").currency == "USD"
    assert SourceFacts(currency="").currency is None
    assert SourceFacts().currency is None


@pytest.mark.parametrize("symbol", ["$", "€", "US$", "dollars"])
def test_a_currency_symbol_is_refused(symbol: str) -> None:
    with pytest.raises(ValidationError):
        SourceFacts(currency=symbol)
