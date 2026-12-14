"""The language an offer is written in, read in code before any LLM step.

An offer written in a language the user does not work in is excluded as early as its text
is known: when it is collected for the sources that list full offers, otherwise once its detail
page is read, before the extraction and the score. Too short a text, or an unclear guess, keeps
the offer: a title alone ("AI Engineer") reads as any language.
"""

import threading

from langdetect import DetectorFactory, LangDetectException, detect_langs
from langdetect.detector_factory import init_factory

MIN_TEXT_CHARS = 200
MIN_PROBABILITY = 0.9

# langdetect draws at random: a fixed seed gives the same answer for the same text.
DetectorFactory.seed = 0
# Its language profiles load on first use, from parallel branches: once, under a lock.
_profiles_lock = threading.Lock()
_profiles_loaded = False


def _load_profiles() -> None:
    global _profiles_loaded
    with _profiles_lock:
        if not _profiles_loaded:
            init_factory()
            _profiles_loaded = True


def detect_offer_language(text: str) -> str | None:
    """ISO 639-1 code of the language `text` is written in, or None when it is unclear."""
    sample = text.strip()
    if len(sample) < MIN_TEXT_CHARS:
        return None
    _load_profiles()
    try:
        best = detect_langs(sample)[0]
    except LangDetectException:
        return None
    if best.prob < MIN_PROBABILITY:
        return None
    return str(best.lang).split("-")[0]  # "zh-cn" -> "zh"; langdetect ships no types


def unaccepted_language(text: str, accepted: list[str]) -> str | None:
    """The language of `text` when it is clear and not one of `accepted`, otherwise None."""
    language = detect_offer_language(text)
    if language is None or language in {code.casefold() for code in accepted}:
        return None
    return language
