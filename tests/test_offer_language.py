"""The language of an offer's text, read in code (synthetic texts)."""

import pytest

from indijobhunter.analysis.offer_language import detect_offer_language, unaccepted_language

ENGLISH = (
    "We are looking for an engineer to design and build AI agents for our internal teams. You "
    "will turn promising ideas into prototypes, then into reliable services used every day by "
    "the operations and sales departments."
)
FRENCH = (
    "Nous recherchons un ingénieur pour concevoir et construire des agents IA pour nos équipes "
    "internes. Vous transformerez des idées prometteuses en prototypes, puis en services fiables "
    "utilisés chaque jour par les équipes opérations et ventes."
)
SPANISH = (
    "Buscamos un ingeniero para diseñar y construir agentes de inteligencia artificial para "
    "nuestros equipos internos. Convertirás ideas prometedoras en prototipos y después en "
    "servicios fiables que los equipos de operaciones y ventas usan cada día."
)


@pytest.mark.parametrize(("text", "language"), [(ENGLISH, "en"), (FRENCH, "fr"), (SPANISH, "es")])
def test_a_paragraph_reads_as_its_language(text: str, language: str) -> None:
    assert detect_offer_language(text) == language


def test_too_short_a_text_has_no_language() -> None:
    # A title or a result card ("Company: ... Location: ...") reads as any language.
    assert detect_offer_language("AI Engineer") is None
    assert detect_offer_language("Company: ACME\nLocation: Madrid, Spain") is None


def test_only_a_clear_language_outside_the_accepted_ones_is_returned() -> None:
    assert unaccepted_language(SPANISH, ["fr", "en"]) == "es"
    assert unaccepted_language(ENGLISH, ["fr", "en"]) is None
    assert unaccepted_language(FRENCH, ["FR"]) is None
    assert unaccepted_language("AI Engineer", ["fr"]) is None
