"""Deduplication helpers: canonical URLs, stable keys and client-gated fuzzy matching.

The same mission can arrive through several sources. Exact keys (site key, canonical URL,
native id) recognise the common cases; fuzzy matching on title and client catches the rest, but
only when the client is known on both sides.
"""

from __future__ import annotations

import hashlib
import re
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from rapidfuzz import fuzz

from indijobhunter.domain.items import OfferCandidate
from indijobhunter.domain.output import SEEN_OFFERS_RETENTION_DAYS
from indijobhunter.domain.text import fold_case_and_accents
from indijobhunter.memory import SeenOffer
from indijobhunter.sources import SOURCE_REGISTRY

# Similar titles are compared with the offers seen in this window, the whole of what memory keeps,
# and merged from this similarity (0 to 100) on.
FUZZY_WINDOW_DAYS = SEEN_OFFERS_RETENTION_DAYS
FUZZY_THRESHOLD = 90.0

# Matched case-sensitively, except the ``utm_`` prefix which is matched case-insensitively.
_TRACKING_PARAMS = frozenset(
    {
        "gclid",
        "fbclid",
        "trk",
        "trkEmail",
        "trackingId",
        "refId",
        "lipi",
        "midToken",
        "midSig",
        "eid",
        "otpToken",
        "ref",
    }
)

_GENDER_MARKER_RE = re.compile(r"(?<!\w)\(?\s*(?:h/f/x|h/f|f/h)\s*\)?(?!\w)")
_NON_WORD_RE = re.compile(r"[\W_]+")


def _is_tracking_param(name: str) -> bool:
    return name.lower().startswith("utm_") or name in _TRACKING_PARAMS


def canonical_url(url: str) -> str:
    """Lowercase scheme and host, drop ``www.``, fragment, tracking params and trailing ``/``."""
    parts = urlsplit(url.strip())
    host = parts.netloc.lower().removeprefix("www.")
    query = sorted(
        (name, value)
        for name, value in parse_qsl(parts.query, keep_blank_values=True)
        if not _is_tracking_param(name)
    )
    path = parts.path.rstrip("/")
    return urlunsplit((parts.scheme.lower(), host, path, urlencode(query), ""))


def site_key(url: str) -> str | None:
    """The key shared by every URL variant of one offer, from the source that knows the site."""
    for spec in SOURCE_REGISTRY.values():
        if spec.url_key is not None and (key := spec.url_key(url)):
            return key
    return None


def listed_by_another_source(candidate: OfferCandidate) -> bool:
    """Whether the candidate's address is an offer of another source's site: an aggregator's copy
    of an offer that source reads first-hand, with the facts its site states."""
    if not candidate.url:
        return False
    for name, spec in SOURCE_REGISTRY.items():
        if spec.url_key is not None and spec.url_key(candidate.url):
            return name != candidate.source
    return False


def native_key(candidate: OfferCandidate) -> str:
    """Exact key of the candidate's own source item: ``native:{source}:{native_id}``."""
    return f"native:{candidate.source}:{candidate.native_id}"


def dedup_keys(candidate: OfferCandidate) -> list[str]:
    """Ordered exact-match keys: site key, canonical URL, then source-native id."""
    keys: list[str] = []
    if candidate.url:
        if key := site_key(candidate.url):
            keys.append(key)
        keys.append(f"url:{canonical_url(candidate.url)}")
    keys.append(native_key(candidate))
    return list(dict.fromkeys(keys))


def offer_id_for(candidate: OfferCandidate) -> str:
    """Stable offer id derived from the strongest dedup key."""
    return hashlib.sha1(dedup_keys(candidate)[0].encode()).hexdigest()[:16]


def normalize_text(text: str | None) -> str | None:
    """Casefold, strip accents and gender markers, replace punctuation; empty gives ``None``."""
    if text is None:
        return None
    normalized = _GENDER_MARKER_RE.sub(" ", fold_case_and_accents(text))
    normalized = _NON_WORD_RE.sub(" ", normalized).strip()
    return normalized or None


def fuzzy_find(
    title: str,
    client: str | None,
    pool: list[SeenOffer],
    threshold: float,
) -> tuple[SeenOffer, float] | None:
    """Find the seen offer with similar title AND client; both must reach ``threshold``.

    The client gate avoids merging different missions that share a generic title. Titles are
    compared with ``token_sort_ratio``, which ignores word order but not extra words, so "data
    engineer" never matches "data engineer gcp bigquery". Offers of one source are compared too:
    an aggregator lists one mission twice (posted on it, and taken from another site). Returns
    the best match by ``min(title_sim, client_sim)`` together with that score.
    """
    client_norm = normalize_text(client)
    if client_norm is None:
        return None
    title_norm = normalize_text(title) or ""
    best: tuple[SeenOffer, float] | None = None
    for seen in pool:
        if seen.client_norm is None:
            continue
        title_sim = fuzz.token_sort_ratio(title_norm, seen.title_norm)
        client_sim = fuzz.ratio(client_norm, seen.client_norm)
        if title_sim < threshold or client_sim < threshold:
            continue
        score = min(title_sim, client_sim)
        if best is None or score > best[1]:
            best = (seen, score)
    return best
