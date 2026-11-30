from collections.abc import Iterable, Iterator
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from langgraph.store.base import BaseStore, PutOp
from langgraph.store.memory import InMemoryStore

from indijobhunter.memory import CollectedWith, Memory, SeenOffer
from indijobhunter.memory_backends import open_postgres_store

NOW = datetime(2026, 10, 20, 12, 0, tzinfo=UTC)


@pytest.fixture(params=["in_memory", pytest.param("postgres", marks=pytest.mark.database)])
def store(request: pytest.FixtureRequest) -> Iterator[BaseStore]:
    """Each store memory runs on: the CLI's, in RAM, and the API's Postgres (on the test
    database, skipped without one)."""
    if request.param == "in_memory":
        yield InMemoryStore()
    else:
        with open_postgres_store(request.getfixturevalue("database_url")) as postgres_store:
            yield postgres_store


def _offer(offer_id: str, keys: list[str], seen_at: datetime = NOW) -> SeenOffer:
    return SeenOffer(
        offer_id=offer_id,
        keys=keys,
        title_norm="python developer",
        client_norm=None,
        sources=["free_work"],
        urls=["https://x/y"],
        first_seen_at=seen_at,
        last_seen_at=seen_at,
        excluded_under=None,
    )


def _any_record(_offer: SeenOffer) -> bool:
    """A predicate every record holds: memory's lookup as such, whatever the profile."""
    return True


def test_cursor_roundtrip(store: BaseStore):
    memory = Memory(store, "a")
    assert memory.get_cursor("other_source") is None
    memory.set_cursor("other_source", NOW)
    assert memory.get_cursor("other_source") == datetime(2026, 10, 20, 12, 0, tzinfo=UTC)


def test_record_and_find_by_any_key(store: BaseStore):
    memory = Memory(store, "a")
    offer = _offer("o1", ["site:freework:abc", "url:https://x/y"])
    memory.record_seen(offer)
    found = memory.find_by_keys(["url:https://nope", "url:https://x/y"], _any_record)
    assert found is not None
    seen, matched = found
    assert seen == offer
    assert matched == "url:https://x/y"
    assert memory.find_by_keys(["url:https://nope"], _any_record) is None
    assert memory.find_by_keys([], _any_record) is None


def test_profiles_are_isolated(store: BaseStore):
    Memory(store, "a").record_seen(_offer("o1", ["url:https://x/y"]))
    assert Memory(store, "b").find_by_keys(["url:https://x/y"], _any_record) is None
    assert Memory(store, "b").recent_seen(NOW - timedelta(days=1)) == []


def test_profile_prefix_does_not_leak(store: BaseStore):
    Memory(store, "ab").record_seen(_offer("o1", ["url:https://x/y"]))
    assert Memory(store, "a").recent_seen(NOW - timedelta(days=1)) == []
    assert Memory(store, "a").find_by_keys(["url:https://x/y"], _any_record) is None


def test_recent_seen_filters_by_date(store: BaseStore):
    memory = Memory(store, "a")
    for offer_id, days in (("old", 40), ("mid", 10), ("new", 1)):
        memory.record_seen(_offer(offer_id, [f"k:{offer_id}"], NOW - timedelta(days=days)))
    recent = memory.recent_seen(NOW - timedelta(days=30))
    assert sorted(o.offer_id for o in recent) == ["mid", "new"]


def test_offers_not_seen_for_the_window_are_forgotten_with_their_keys(store: BaseStore):
    memory = Memory(store, "a")
    memory.record_seen(_offer("old", ["k:old", "k:shared"], NOW - timedelta(days=31)))
    memory.record_seen(_offer("new", ["k:new"], NOW - timedelta(days=2)))
    # A key of the old offer has since moved to another offer: it stays that offer's.
    memory.record_seen(_offer("moved", ["k:shared"], NOW - timedelta(days=1)))

    assert memory.forget_seen_before(NOW - timedelta(days=30)) == 1

    assert memory.find_by_keys(["k:old"], _any_record) is None
    assert sorted(o.offer_id for o in memory.recent_seen(NOW - timedelta(days=365))) == [
        "moved",
        "new",
    ]
    found = memory.find_by_keys(["k:shared"], _any_record)
    assert found is not None and found[0].offer_id == "moved"
    assert memory.forget_seen_before(NOW - timedelta(days=30)) == 0


def test_every_seen_offer_is_read_once(store: BaseStore):
    """Several runs' worth of offers, each run's written in one batch (on Postgres, rows of one
    batch share their write time, which a read in pages ordered by it skipped and repeated)."""
    memory = Memory(store, "a")
    written = [f"r{run}-o{i}" for run in range(4) for i in range(600)]
    for run in range(4):
        memory.record_seen(*(_offer(f"r{run}-o{i}", [f"k:{run}:{i}"]) for i in range(600)))
    read = [offer.offer_id for offer in memory.recent_seen(NOW - timedelta(days=1))]
    assert len(read) == len(set(read)), "an offer read twice"
    assert set(read) == set(written), "an offer never read"


def test_add_source_appends_without_duplicates(store: BaseStore):
    memory = Memory(store, "a")
    memory.record_seen(_offer("o1", ["k:1"]))
    later = NOW + timedelta(hours=2)
    memory.add_source("o1", "other_source", "https://mail/z", later, keys=["k:2"])
    memory.add_source("o1", "other_source", "https://mail/z", later)
    found = memory.find_by_keys(["k:1"], _any_record)
    assert found is not None
    seen, _ = found
    assert seen.sources == ["free_work", "other_source"]
    assert seen.urls == ["https://x/y", "https://mail/z"]
    assert seen.keys == ["k:1", "k:2"]
    assert seen.last_seen_at == later
    assert seen.first_seen_at == NOW
    # The merged variant key now resolves to the same offer.
    variant = memory.find_by_keys(["k:2"], _any_record)
    assert variant is not None
    assert variant[0].offer_id == "o1"


def test_add_source_without_url_and_unknown_offer(store: BaseStore):
    memory = Memory(store, "a")
    memory.add_source("missing", "other_source", None, NOW)  # no-op, no crash
    memory.record_seen(_offer("o1", ["k:1"]))
    memory.add_source("o1", "other_source", None, NOW)
    found = memory.find_by_keys(["k:1"], _any_record)
    assert found is not None
    assert found[0].urls == ["https://x/y"]


class _CountingStore(InMemoryStore):
    """InMemoryStore recording every batch of ops and every direct put."""

    def __init__(self) -> None:
        super().__init__()
        self.batches: list[list[Any]] = []
        self.direct_puts = 0

    def batch(self, ops: Iterable[Any]) -> list[Any]:
        ops = list(ops)
        self.batches.append(ops)
        return super().batch(ops)

    def put(self, *args: Any, **kwargs: Any) -> None:
        self.direct_puts += 1
        super().put(*args, **kwargs)


def _write_batches(store: _CountingStore) -> list[list[PutOp]]:
    return [b for b in store.batches if all(isinstance(op, PutOp) for op in b)]


def test_record_seen_writes_offer_and_keys_in_one_batch():
    counting = _CountingStore()
    memory = Memory(counting, "a")
    memory.record_seen(_offer("o1", ["k:1", "k:2"]))
    assert counting.direct_puts == 0
    batches = _write_batches(counting)
    assert len(batches) == 1
    assert len(batches[0]) == 3
    assert all(op.index is False for op in batches[0])
    found = memory.find_by_keys(["k:2"], _any_record)
    assert found is not None and found[0].offer_id == "o1"


def test_add_source_writes_offer_and_keys_in_one_batch():
    counting = _CountingStore()
    memory = Memory(counting, "a")
    memory.record_seen(_offer("o1", ["k:1"]))
    counting.batches.clear()
    memory.add_source("o1", "other_source", "https://z", NOW, keys=["k:9"])
    batches = _write_batches(counting)
    assert len(batches) == 1
    assert counting.direct_puts == 0
    found = memory.find_by_keys(["k:9"], _any_record)
    assert found is not None and found[0].sources == ["free_work", "other_source"]


def test_plain_puts_are_not_vector_indexed():
    counting = _CountingStore()
    puts: list[Any] = []
    original = counting.put

    def spy(*args: Any, **kwargs: Any) -> None:
        puts.append(kwargs)
        original(*args, **kwargs)

    counting.put = spy  # type: ignore[method-assign]
    memory = Memory(counting, "a")
    memory.set_cursor("other_source", NOW)
    memory.set_collected_with("free_work", CollectedWith(profile="p", keywords=["agents IA"]))
    assert len(puts) == 2
    assert all(kwargs.get("index") is False for kwargs in puts)


def test_what_a_source_read_with_roundtrip(store: BaseStore):
    memory = Memory(store, "a")
    assert memory.get_collected_with("free_work") is None
    with_keywords = CollectedWith(profile="p1", keywords=["RAG", "LLM"])
    memory.set_collected_with("free_work", with_keywords)
    assert memory.get_collected_with("free_work") == with_keywords
    without = CollectedWith(profile="p2", keywords=None)  # a source that searches no keyword
    memory.set_collected_with("free_work", without)
    assert memory.get_collected_with("free_work") == without


def test_what_a_source_read_with_is_scoped_by_profile_and_source(store: BaseStore):
    Memory(store, "a").set_collected_with("free_work", CollectedWith(profile="p", keywords=["RAG"]))
    assert Memory(store, "b").get_collected_with("free_work") is None
    assert Memory(store, "a").get_collected_with("linkedin") is None


def test_an_offer_recorded_again_keeps_its_keys_sources_and_first_sighting(store: BaseStore):
    """An offer a run judges again under another profile: its record keeps what it had, so the
    index entries of its merged copies go with it when it is forgotten."""
    memory = Memory(store, "a")
    first = _offer("o1", ["k:1", "k:copy"], NOW - timedelta(days=3))
    memory.record_seen(first.model_copy(update={"excluded_under": "old profile"}))
    again = _offer("o1", ["k:1"], NOW).model_copy(
        update={"sources": ["collective"], "urls": ["https://x/z"]}
    )
    memory.record_seen(again)
    found = memory.find_by_keys(["k:copy"], _any_record)
    assert found is not None
    seen, _ = found
    assert seen.keys == ["k:1", "k:copy"]
    assert seen.sources == ["free_work", "collective"]
    assert seen.urls == ["https://x/y", "https://x/z"]
    assert (seen.first_seen_at, seen.last_seen_at) == (NOW - timedelta(days=3), NOW)
    assert seen.excluded_under is None  # the new verdict: qualified
    memory.forget_seen_before(NOW + timedelta(days=1))
    assert memory.find_by_keys(["k:copy"], _any_record) is None
    assert store.search(("a", "seen_keys")) == []


def test_find_by_keys_passes_over_records_that_do_not_hold(store: BaseStore):
    memory = Memory(store, "a")
    memory.record_seen(
        _offer("old", ["k:1"]).model_copy(update={"excluded_under": "old profile"}),
        _offer("kept", ["k:2"]),
    )
    found = memory.find_by_keys(["k:1", "k:2"], lambda seen: seen.excluded_under is None)
    assert found is not None and found[0].offer_id == "kept"
    assert memory.find_by_keys(["k:1"], lambda seen: seen.excluded_under is None) is None
