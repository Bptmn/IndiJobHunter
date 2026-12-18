"""The API's runs in its logs, readable while they go: each step as it starts, advances and ends.

The interface follows a run through its status; whoever reads the API's logs
(`docker compose logs -f api`) follows it here, from the same events. One line when a step starts,
a few while a fan-out goes (its first branch, then each tenth of them, every branch when there are
ten or fewer), one when it ends (its time and the lists it wrote), and one when the run ends with
its totals. Steps are named by their graph node (docs/run-graph.md).
"""

import logging
from datetime import datetime, timedelta

from indijobhunter.domain.output import RunSummary

logger = logging.getLogger(__name__)


def format_duration(duration: timedelta) -> str:
    """`0.4 s`, `12 s`, `6 min 12 s`, `1 h 3 min`."""
    seconds = duration.total_seconds()
    if seconds < 10:
        return f"{seconds:.1f} s"
    minutes, rest = divmod(round(seconds), 60)
    if minutes == 0:
        return f"{rest} s"
    if minutes < 60:
        return f"{minutes} min {rest} s"
    hours, minutes = divmod(minutes, 60)
    return f"{hours} h {minutes} min"


def _reaches_a_tenth(finished: int, started: int) -> bool:
    """Whether `finished` branches out of `started` is the first one or crosses a tenth."""
    return finished == 1 or finished * 10 // started > (finished - 1) * 10 // started


def _totals(summary: RunSummary) -> str:
    items = sum(summary.items_by_source.values())
    by_source = ", ".join(
        f"{name} {count}"
        for name, count in sorted(summary.items_by_source.items(), key=lambda pair: -pair[1])
    )
    parts = [
        f"{items} items ({by_source})",
        f"{summary.already_seen_count} already seen",
        f"{summary.merged_count} merged",
    ]
    parts += [f"{count} {status}" for status, count in summary.offers_by_status.items()]
    parts.append(f"${summary.total_cost_usd:.2f}")
    if summary.failed_sources:
        parts.append(f"failed sources: {', '.join(summary.failed_sources)}")
    if summary.dry_run:
        parts.append("dry run")
    return ", ".join(parts)


class RunLog:
    """The log lines of one run, written from the run's own thread."""

    def __init__(self, run_id: str) -> None:
        self._run_id = run_id
        self._stage_started_at: dict[str, datetime] = {}

    def _info(self, message: str) -> None:
        logger.info("run %s: %s", self._run_id, message)

    def run_started(self, resumed: bool = False, rerun_sources: list[str] | None = None) -> None:
        if rerun_sources:
            self._info(f"started again for its failed sources: {', '.join(rerun_sources)}")
        else:
            self._info("taken up after a restart" if resumed else "started")

    def stage_started(self, node: str, at: datetime) -> None:
        # Every branch of a fan-out reports its start; the step starts with the first one.
        if node not in self._stage_started_at:
            self._stage_started_at[node] = at
            self._info(f"{node} started")

    def branch_finished(
        self, node: str, at: datetime, finished: int, started: int, counts: dict[str, int]
    ) -> None:
        """Log a branch of `node` that finished: the step's end, or its progress now and then."""
        if finished >= started:
            took = format_duration(at - self._stage_started_at.get(node, at))
            written = ", ".join(f"{key} {count}" for key, count in counts.items())
            self._info(f"{node} finished in {took}" + (f": {written}" if written else ""))
        elif _reaches_a_tenth(finished, started):
            self._info(f"{node} {finished}/{started} done")

    def pages_gone_through(self, node: str, source: str, count: int, total: int) -> None:
        """Log how many detail pages a source went through, once every offer's way ended."""
        self._info(f"{node}: {source} went through {count} of {total} pages")

    def run_completed(self, summary: RunSummary, took: timedelta, rerun: bool = False) -> None:
        if rerun:
            # A rerun's summary is the run it completes, its own totals added in.
            self._info(
                f"its failed sources ran again in {format_duration(took)}; "
                f"the run now: {_totals(summary)}"
            )
        else:
            self._info(f"completed in {format_duration(took)}: {_totals(summary)}")

    def run_failed(self, error: str, took: timedelta) -> None:
        self._info(f"failed after {format_duration(took)}: {error}")

    def run_stopped(self, cost_usd: float, took: timedelta) -> None:
        self._info(f"stopped by its user after {format_duration(took)}, ${cost_usd:.2f} spent")

    def run_paused(self, cost_usd: float, took: timedelta, taken_up: bool = True) -> None:
        what_next = (
            "the next start of the API takes it up"
            if taken_up
            else "a rerun is never taken up: its sources can run again"
        )
        self._info(
            f"paused for a restart after {format_duration(took)}, ${cost_usd:.2f} spent here; "
            + what_next
        )
