"""The memory of a profile: what its runs learned, over a LangGraph ``BaseStore``.

Part of the core. It remembers seen offers (and the dedup keys that identify them, and the
profile that excluded an excluded one), per-source cursors, what each source last read its whole
window with (the profile, and the keywords of a source that searches by keyword) and the last
summary of the user's triage. A seen offer is forgotten once it has not been seen for a while
(`forget_seen_before`), so memory stays the size of the window the user reads.
Every namespace starts with the profile's key (the profile file's name for the CLI, `profile` in
the API's database), so one store serves every profile without them seeing each other's data.
Where the store lives (in RAM for a CLI run, Postgres for the API's) is chosen by the assembly:
see `memory_backends`.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from datetime import datetime

from langgraph.store.base import BaseStore, GetOp, Item, Op, PutOp
from pydantic import BaseModel

from indijobhunter.domain.triage import TriageSummary

logger = logging.getLogger(__name__)

# The kinds of what memory holds that a deletion of offers reaches (api/offer_deletion.py): the
# offers seen, the keys that point to each, and where each source restarts.
SEEN_OFFERS = "seen_offers"
SEEN_KEYS = "seen_keys"
SOURCE_CURSORS = "source_cursors"

# The most seen offers read at once, in one query: memory holds the offers of the last 30 days,
# some thousands. Never in pages: the store orders a search by its rows' write time, which the
# offers of one run, written in one batch, share on Postgres, so pages read with an offset skip
# some offers and repeat others (PostgreSQL: LIMIT and OFFSET need a unique order).
_MAX_SEEN_OFFERS = 100_000


class SeenOffer(BaseModel):
    """Record of an offer already seen, with every dedup key that identifies it."""

    offer_id: str
    keys: list[str]
    title_norm: str
    client_norm: str | None
    sources: list[str]
    urls: list[str]
    first_seen_at: datetime
    last_seen_at: datetime
    # The fingerprint of the profile that excluded the offer (`Profile.fingerprint`), or None
    # for an offer a run qualified: a run under another profile judges an excluded offer again.
    excluded_under: str | None


class CollectedWith(BaseModel):
    """What a source last read its whole window with: the profile's fingerprint, and the
    keywords of a source that searches by keyword (None for one that does not)."""

    profile: str
    keywords: list[str] | None


class Memory:
    """Remembered state of one profile, stored under ``(profile_key, <kind>)`` namespaces."""

    def __init__(self, store: BaseStore, profile_key: str) -> None:
        self._store = store
        self._profile_key = profile_key

    def _namespace(self, kind: str) -> tuple[str, str]:
        return (self._profile_key, kind)

    # Source cursors -----------------------------------------------------------------

    def get_cursor(self, source: str) -> datetime | None:
        item = self._store.get(self._namespace(SOURCE_CURSORS), source)
        if item is None:
            return None
        return datetime.fromisoformat(item.value["value"])

    def set_cursor(self, source: str, value: datetime) -> None:
        self._store.put(
            self._namespace(SOURCE_CURSORS), source, {"value": value.isoformat()}, index=False
        )

    # Seen offers --------------------------------------------------------------------

    def find_by_keys(
        self, keys: list[str], holds: Callable[[SeenOffer], bool]
    ) -> tuple[SeenOffer, str] | None:
        """Return the first known offer matching one of ``keys`` whose record ``holds``, and the
        key that matched."""
        for key, index in zip(keys, self._offer_ids_of_keys(keys), strict=True):
            if index is None:
                continue
            offer = self._get_offer(index)
            if offer is not None and holds(offer):
                return offer, key
        return None

    def recent_seen(self, since: datetime) -> list[SeenOffer]:
        """Return the offers whose ``last_seen_at`` is at or after ``since``."""
        return [offer for offer in self._all_seen() if offer.last_seen_at >= since]

    def forget_seen_before(self, cutoff: datetime) -> int:
        """Forget the offers last seen before ``cutoff``, with the key index entries that still
        point to them (a key may have moved to a newer offer since); return how many."""
        old = [offer for offer in self._all_seen() if offer.last_seen_at < cutoff]
        owned_keys = [(offer.offer_id, key) for offer in old for key in offer.keys]
        pointed_to = self._offer_ids_of_keys([key for _, key in owned_keys])
        ops: list[Op] = [PutOp(self._namespace(SEEN_OFFERS), o.offer_id, None) for o in old]
        ops += [
            PutOp(self._namespace(SEEN_KEYS), key, None)
            for (offer_id, key), index in zip(owned_keys, pointed_to, strict=True)
            if index == offer_id
        ]
        if ops:
            self._store.batch(ops)
        return len(old)

    def record_seen(self, *offers: SeenOffer) -> None:
        """Write each offer's record and one index entry per dedup key, in two store calls (on
        Postgres, two round trips).

        An offer already recorded (one a run judges again under another profile) keeps the keys,
        sources and URLs of its record and its first sighting, so the index entries of its merged
        copies stay its own and go with it when it is forgotten."""
        if not offers:
            return
        recorded = self._get_offers([offer.offer_id for offer in offers])
        self._write(*(_with_record(offer, recorded.get(offer.offer_id)) for offer in offers))

    def _write(self, *offers: SeenOffer) -> None:
        """Write each record as it is, with one index entry per dedup key, in one store call."""
        ops: list[Op] = []
        for offer in offers:
            ops.append(
                PutOp(
                    self._namespace(SEEN_OFFERS),
                    offer.offer_id,
                    offer.model_dump(mode="json"),
                    index=False,
                )
            )
            ops.extend(
                PutOp(self._namespace(SEEN_KEYS), key, {"offer_id": offer.offer_id}, index=False)
                for key in offer.keys
            )
        self._store.batch(ops)

    def add_source(
        self,
        offer_id: str,
        source: str,
        url: str | None,
        seen_at: datetime,
        keys: list[str] | None = None,
    ) -> None:
        """Attach a new source, URL and dedup keys to a known offer and bump ``last_seen_at``.

        Indexing ``keys`` lets merged variants be recognised on later runs. Unknown offers
        are ignored.
        """
        offer = self._get_offer(offer_id)
        if offer is None:
            return
        if source not in offer.sources:
            offer.sources.append(source)
        if url is not None and url not in offer.urls:
            offer.urls.append(url)
        new_keys = [key for key in keys or [] if key not in offer.keys]
        offer.keys.extend(new_keys)
        offer.last_seen_at = max(offer.last_seen_at, seen_at)
        self._write(offer)  # its whole record, read just above

    # What each source read its window with -------------------------------------------

    def get_collected_with(self, source: str) -> CollectedWith | None:
        """What `source` last read its whole window with (None before the first time)."""
        item = self._store.get(self._namespace("collected_with"), source)
        return None if item is None else CollectedWith.model_validate(item.value)

    def set_collected_with(self, source: str, collected: CollectedWith) -> None:
        self._store.put(
            self._namespace("collected_with"),
            source,
            collected.model_dump(mode="json"),
            index=False,
        )

    # Triage summary ------------------------------------------------------------------

    def get_triage_summary(self) -> TriageSummary | None:
        item = self._store.get(self._namespace("triage_summary"), "last")
        return None if item is None else TriageSummary.model_validate(item.value)

    def set_triage_summary(self, summary: TriageSummary) -> None:
        self._store.put(
            self._namespace("triage_summary"), "last", summary.model_dump(mode="json"), index=False
        )

    # Internals ----------------------------------------------------------------------

    def _all_seen(self) -> list[SeenOffer]:
        """Every offer memory holds, each once."""
        items = self._store.search(self._namespace(SEEN_OFFERS), limit=_MAX_SEEN_OFFERS)
        if len(items) == _MAX_SEEN_OFFERS:
            logger.warning(
                "memory holds %d seen offers or more: those past them are left out of the "
                "deduplication by title and of the forgetting",
                _MAX_SEEN_OFFERS,
            )
        return [SeenOffer.model_validate(item.value) for item in items]

    def _offer_ids_of_keys(self, keys: list[str]) -> list[str | None]:
        """The id of the offer each key points to (None for an unknown key), read in one store
        call: on Postgres, each call is a round trip to the database."""
        found = self._store.batch([GetOp(self._namespace(SEEN_KEYS), key) for key in keys])
        return [item.value["offer_id"] if isinstance(item, Item) else None for item in found]

    def _get_offer(self, offer_id: str) -> SeenOffer | None:
        item = self._store.get(self._namespace(SEEN_OFFERS), offer_id)
        return None if item is None else SeenOffer.model_validate(item.value)

    def _get_offers(self, offer_ids: list[str]) -> dict[str, SeenOffer]:
        """The records of those of ``offer_ids`` memory holds, read in one store call."""
        found = self._store.batch(
            [GetOp(self._namespace(SEEN_OFFERS), offer_id) for offer_id in offer_ids]
        )
        offers = [SeenOffer.model_validate(item.value) for item in found if isinstance(item, Item)]
        return {offer.offer_id: offer for offer in offers}


def _with_record(new: SeenOffer, recorded: SeenOffer | None) -> SeenOffer:
    """``new``, with the keys, sources and URLs of the offer's earlier record and its first
    sighting; the verdict and the last sighting are ``new``'s."""
    if recorded is None:
        return new
    return new.model_copy(
        update={
            "keys": list(dict.fromkeys([*recorded.keys, *new.keys])),
            "sources": list(dict.fromkeys([*recorded.sources, *new.sources])),
            "urls": list(dict.fromkeys([*recorded.urls, *new.urls])),
            "first_seen_at": min(recorded.first_seen_at, new.first_seen_at),
            "last_seen_at": max(recorded.last_seen_at, new.last_seen_at),
        }
    )
