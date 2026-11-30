"""Text comparison shared by the analysis and the sources: case and accents ignored, whole words.

French offers mix "Sécurité", "securite" and "SÉCURITÉ"; every comparison of the project folds
them the same way.
"""

import re
import unicodedata
from functools import cache


def fold_case_and_accents(text: str) -> str:
    """Casefold and strip accents, so "Sécurité" matches "securite" and "SÉCURITÉ"."""
    decomposed = unicodedata.normalize("NFKD", text.casefold())
    return "".join(char for char in decomposed if not unicodedata.combining(char))


@cache  # a profile's few terms are matched against every offer of a run
def whole_words_pattern(term: str) -> re.Pattern[str]:
    """`term` as whole words, to search in text folded by `fold_case_and_accents`.

    "Test" does not match "Testeur" and "IA" does not match "media", but an edge of `term` that
    is not alphanumeric needs no boundary, so ".NET" matches "ASP.NET". The words of `term` may
    be separated by any whitespace.
    """
    words = r"\s+".join(re.escape(word) for word in fold_case_and_accents(term).split())
    left = r"(?<![a-z0-9])" if term[:1].isalnum() else ""
    right = r"(?![a-z0-9])" if term[-1:].isalnum() else ""
    return re.compile(left + words + right)
