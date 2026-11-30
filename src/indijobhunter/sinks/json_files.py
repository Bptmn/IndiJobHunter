"""`json_files` sink: one folder per run with the events, the offers and the run summary."""

import os
from datetime import UTC
from pathlib import Path

from indijobhunter.domain.output import (
    EVENT_ADAPTER,
    Event,
    OfferEvent,
    QualifiedOffer,
    RunSummary,
)
from indijobhunter.sinks.base import register_sink

EVENTS_FILE = "events.jsonl"
OFFERS_FILE = "offers.jsonl"
SUMMARY_FILE = "summary.json"


def run_dir_for(output_dir: Path, summary: RunSummary) -> Path:
    """`<output_dir>/<profile_key>/runs/<UTC start time>_<run id>`.

    The whole run id: two runs started within the same second share the start of their UUIDv7.
    """
    stamp = summary.started_at.astimezone(UTC).strftime("%Y%m%dT%H%M%SZ")
    return output_dir / summary.profile_key / "runs" / f"{stamp}_{summary.run_id}"


def _write_atomic(path: Path, data: bytes) -> None:
    """Write next to the target then replace it, so readers never see a partial file."""
    tmp = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    try:
        tmp.write_bytes(data)
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)


def _as_jsonl(items: list[bytes]) -> bytes:
    return b"".join(item + b"\n" for item in items)


class JsonFilesSink:
    name = "json_files"

    def __init__(self, output_dir: Path) -> None:
        self.output_dir = output_dir

    def emit_offer(self, event: OfferEvent) -> None:
        """Nothing until the run ends: its folder is written at once, each file atomically."""

    def emit(self, events: list[Event], summary: RunSummary) -> None:
        """Write the run folder: offers, events and summary, each file atomically."""
        run_dir = run_dir_for(self.output_dir, summary)
        run_dir.mkdir(parents=True, exist_ok=True)

        # One line per offer_id; an offer emitted twice keeps its last version.
        offers: dict[str, QualifiedOffer] = {}
        for event in events:
            if isinstance(event, OfferEvent):
                offers[event.offer.offer_id] = event.offer

        _write_atomic(
            run_dir / EVENTS_FILE, _as_jsonl([EVENT_ADAPTER.dump_json(e) for e in events])
        )
        _write_atomic(
            run_dir / OFFERS_FILE,
            _as_jsonl([o.model_dump_json().encode() for o in offers.values()]),
        )
        _write_atomic(run_dir / SUMMARY_FILE, summary.model_dump_json(indent=2).encode() + b"\n")


register_sink(JsonFilesSink.name, lambda settings: JsonFilesSink(settings.output_dir))
