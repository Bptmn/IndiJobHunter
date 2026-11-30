"""Title exclusion: the profile's `title_exclusions` drop an offer, in code, before any LLM."""

from indijobhunter.domain.text import fold_case_and_accents, whole_words_pattern


def matched_title_exclusion(title: str, terms: list[str]) -> str | None:
    """The first term of ``terms`` found in ``title`` as whole words, or None."""
    folded = fold_case_and_accents(title)
    return next((term for term in terms if whole_words_pattern(term).search(folded)), None)
