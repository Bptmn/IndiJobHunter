"""A run's progress in the terminal, for a person to read: each step as it starts, advances and
ends.

A blank line and a sign when a step starts, a few lines while a fan-out goes (its first branch,
then each fifth of them), one when it ends with what it found. The steps of each offer's own way
(relevance, detail page, qualification) show as one step, `analyse_offer`, ending with what each
of them found. The steps that tell a person nothing are left out: the triage summary (a CLI run
has no inbox), the planning and the writing (instant, and the outputs print the results). Plain
lines, not a live display: the console output prints its offers and tables while the run goes,
and lines never get mixed with them.
"""

import logging
from collections import Counter
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime

import typer

from indijobhunter.graph.progress import SourceProgress
from indijobhunter.runner import StageProgress
from indijobhunter.sources import SOURCE_REGISTRY
from indijobhunter.sources.http import RETRY_LOG_FIELD

INDENT = "   "
# The graph's nodes (docs/run-graph.md) a person follows, as the terminal names them; the others
# (`summarize_triage`, `plan_collection`, `emit_and_commit`) show nothing.
STAGE_LABELS = {
    "collect_offers": "🔎 Collecting offers from the sources",
    "pre_filter_offers": "🧹 Filtering in code: duplicates, your rules",
    "analyse_offer": "🤖 Analysing each offer with AI: relevance, details, facts, score",
}
# What a fan-out's branches are, for the lines while it goes; each source of the collection says
# its own end instead (`show_source`).
BRANCH_LABELS = {"analyse_offer": "offers analysed"}
# What a step's lists mean (the state's keys, graph/state.py), for its last line, in this order;
# the new offers sent to the AI and the offers kept are told apart (`_found`).
COUNT_LABELS = {
    ("collect_offers", "raw_items"): "offers collected",
    ("pre_filter_offers", "results"): "excluded by your rules",
    ("pre_filter_offers", "merges"): "duplicates merged",
    # A CLI run's memory starts empty: what it counts as seen, a source listed twice.
    ("pre_filter_offers", "already_seen_count"): "listed twice",
    ("rate_relevance", "relevant"): "relevant",
}


def _not_a_retry(record: logging.LogRecord) -> bool:
    return not getattr(record, RETRY_LOG_FIELD, False)


def _reaches_a_fifth(finished: int, started: int) -> bool:
    return finished == 1 or finished * 5 // started > (finished - 1) * 5 // started


class RunProgress:
    """Prints the run's steps: pass `show` as the runner's `on_stage_progress`, `show_source` as
    its `on_source_progress`, and run it within `quieting_retries`."""

    def __init__(self) -> None:
        self._started: Counter[str] = Counter()
        self._finished: Counter[str] = Counter()
        # Per step, its counts by (node, key): a step's own, or its offers' steps'.
        self._counts: dict[str, Counter[tuple[str, str]]] = {}
        self._started_at: dict[str, datetime] = {}
        # The offers' outcomes so far, by step and status: off-topic, kept, in error.
        self._outcomes: Counter[tuple[str, str]] = Counter()
        self._source_started_at: dict[str, datetime] = {}

    def show_source(self, progress: SourceProgress) -> None:
        """Each source of the collection named as it ends, with its offers or its failure."""
        if progress.node != "collect_offers":
            return
        if progress.event == "started":
            self._source_started_at[progress.source] = progress.at
            return
        spec = SOURCE_REGISTRY.get(progress.source)
        name = spec.display_name if spec else progress.source
        began = self._source_started_at.get(progress.source, progress.at)
        seconds = (progress.at - began).total_seconds()
        if progress.event == "finished":
            typer.echo(f"{INDENT}✓ {name}: {progress.count} offers · {seconds:.0f} s")
        elif progress.event == "failed":
            typer.echo(f"{INDENT}✗ {name}: not read, the result says why · {seconds:.0f} s")

    @contextmanager
    def quieting_retries(self) -> Iterator[None]:
        """While the run goes, the requests the shared client sends again print nothing, as in
        the interface: LinkedIn asks a reader to slow down a few times a run and serves it after,
        and a warning each read as a source that does not work. A source that fails says so."""
        logger = logging.getLogger("indijobhunter.sources.http")
        logger.addFilter(_not_a_retry)
        try:
            yield
        finally:
            logger.removeFilter(_not_a_retry)

    def show(self, progress: StageProgress) -> None:
        node = progress.node
        if node not in STAGE_LABELS and progress.within is None:
            return
        if progress.within is not None:
            # A step of an offer's own way: its counts go to the step it runs inside.
            if progress.event == "finished":
                self._counts.setdefault(progress.within, Counter()).update(
                    {(node, key): count for key, count in progress.counts.items()}
                )
                self._outcomes.update(
                    {(node, status): count for status, count in progress.offers_by_status.items()}
                )
            return
        if progress.event == "started":
            # The branches of a fan-out all start together; the step starts with the first.
            self._started[node] += 1
            if node not in self._started_at:
                self._started_at[node] = progress.at
                typer.echo("")
                typer.secho(STAGE_LABELS[node], bold=True)
            return
        self._finished[node] += 1
        if node != "analyse_offer":  # its own update repeats what its steps told
            self._counts.setdefault(node, Counter()).update(
                {(node, key): count for key, count in progress.counts.items()}
            )
        finished, started = self._finished[node], self._started[node]
        if finished >= started:
            seconds = (progress.at - self._started_at.get(node, progress.at)).total_seconds()
            typer.echo(f"{INDENT}✓ {self._found(node, finished)} · {seconds:.0f} s")
        elif node in BRANCH_LABELS and started > 1 and _reaches_a_fifth(finished, started):
            typer.echo(f"{INDENT}{finished}/{started} {BRANCH_LABELS[node]}")

    def _found(self, node: str, finished: int) -> str:
        """What a step found, for its last line."""
        counts = self._counts.get(node, Counter())
        told = [f"{counts[key]} {label}" for key, label in COUNT_LABELS.items() if counts[key]]
        if node == "pre_filter_offers":
            # The new offers: the items collected neither seen (in memory, or twice in a feed) nor
            # merged nor excluded. A limited run (`--limit`) sends the newest of them to the AI:
            # said in numbers.
            collection = self._counts.get("collect_offers", Counter())
            collected = collection[("collect_offers", "raw_items")]
            aside = ("merges", "already_seen_count", "results")
            new = collected - sum(counts[(node, key)] for key in aside)
            to_rate = counts[(node, "to_rate")]
            if to_rate < new:
                sent = f"{to_rate} of the {new} new offers sent to the AI (the run's limit)"
            else:
                sent = f"{to_rate} new offers to analyse"
            return ", ".join([sent, *told])
        if node == "analyse_offer":
            off_topic = self._outcomes[("rate_relevance", "excluded")]
            kept = self._outcomes[("qualify_offer", "qualified")]
            outcomes = self._outcomes.items()
            errors = sum(count for (_, status), count in outcomes if status == "error")
            parts = [f"{off_topic} off-topic", *told, f"{kept} kept"]
            if errors:
                parts.append(f"{errors} in error")
            return f"{finished} offers analysed: " + ", ".join(parts)
        return ", ".join(told) or "done"
