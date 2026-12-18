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


@cache  # a search's few words are matched against every offer of the inbox
def word_start_pattern(word: str) -> re.Pattern[str]:
    """`word` at the start of a word, to search in text folded by `fold_case_and_accents`.

    A search matches as it is typed: "kube" matches "Kubernetes" and "sécu" matches "securite",
    while "IA" does not match "media". An edge of `word` that is not alphanumeric needs no
    boundary, so ".net" matches "ASP.NET".
    """
    folded = fold_case_and_accents(word)
    left = r"(?<![a-z0-9])" if folded[:1].isalnum() else ""
    return re.compile(left + re.escape(folded))
