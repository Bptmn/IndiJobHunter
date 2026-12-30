"""One search of the MCP server: the app's run, in a thread of the server's process, its LLM steps
answered by the conversation through a `JudgementQueue`.

A search reads the last day only, every source from 24 hours before its start whatever it read
before (`RunOptions.window_only`), with the memory of the offers seen in the folder's SQLite file:
an offer judged on an earlier day is set aside, one listed by several sites is judged once. Its
result is written to the folder once it ends, so a later conversation reads the last report.
"""

import contextlib
import logging
import os
import threading
from collections import Counter
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Literal

from langsmith import tracing_context
from pydantic import ValidationError

from indijobhunter.config.errors import ConfigError
from indijobhunter.domain.output import RunResult
from indijobhunter.graph.build import OFFER_NODE
from indijobhunter.graph.progress import SourceProgress
from indijobhunter.graph.state import RunStoppedError
from indijobhunter.llm.delegated import DelegatedLLMClient, JudgementQueue
from indijobhunter.mcp_server.setup import Home, setup_problems
from indijobhunter.memory_backends import open_sqlite_store
from indijobhunter.runner import (
    RunnerError,
    RunOptions,
    StageProgress,
    run_watch_pass_with_parameters,
)

logger = logging.getLogger(__name__)

SearchState = Literal["collecting", "judging", "finished", "failed", "stopped"]


class SearchRefusedError(Exception):
    """A search cannot start; the message says why, for the user."""


@dataclass
class SearchProgress:
    """How far the search has gone, from the run's progress."""

    state: SearchState = "collecting"
    sources: dict[str, str] = field(default_factory=dict)  # name -> started, N offers, failed
    to_judge: int | None = None  # new offers the code filters kept, for the AI
    excluded_by_code: int = 0
    finished_offers: Counter[str] = field(default_factory=Counter)  # by status
    error: str | None = None


@contextlib.contextmanager
def _folder_lock(home: Home) -> Iterator[bool]:
    """Hold the folder's lock while a search goes, so two processes (two conversations) never
    search the same memory at once; False when another holds it. POSIX only: elsewhere, none."""
    try:
        import fcntl  # absent on Windows
    except ImportError:
        yield True
        return
    descriptor = os.open(home.lock_path, os.O_WRONLY | os.O_CREAT, 0o600)
    with os.fdopen(descriptor, "w") as lock_file:
        try:
            fcntl.flock(lock_file, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            yield False
            return
        try:
            yield True
        finally:
            fcntl.flock(lock_file, fcntl.LOCK_UN)


class Search:
    """One search going or ended in this process."""

    def __init__(self, home: Home) -> None:
        self.home = home
        self.queue = JudgementQueue()
        self.progress = SearchProgress()
        self.run_id: str | None = None
        self.started_at = datetime.now(UTC)
        self.result: RunResult | None = None
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, name="indijobhunter-search", daemon=True)
        self._lock = threading.Lock()

    def start(self) -> None:
        problems = setup_problems(self.home)
        if problems:
            topics = ", ".join(problems)
            raise SearchRefusedError(
                f"the setup is not finished ({topics}): call indijobhunter_get_setup and ask the "
                "user the questions it lists"
            )
        self._thread.start()

    @property
    def is_going(self) -> bool:
        return self._thread.is_alive()

    def snapshot(self) -> SearchProgress:
        """A copy of the progress, which the search's thread goes on changing."""
        with self._lock:
            return SearchProgress(
                state=self.progress.state,
                sources=dict(self.progress.sources),
                to_judge=self.progress.to_judge,
                excluded_by_code=self.progress.excluded_by_code,
                finished_offers=Counter(self.progress.finished_offers),
                error=self.progress.error,
            )

    def stop(self) -> None:
        self._stop.set()
        self.queue.close("the search was stopped")

    def wait(self, seconds: float) -> bool:
        """Wait up to `seconds` for the search to end; whether it ended."""
        self._thread.join(seconds)
        return not self._thread.is_alive()

    # In the search's thread ----------------------------------------------------------------

    def _run(self) -> None:
        try:
            with _folder_lock(self.home) as held:
                if not held:
                    raise SearchRefusedError("another conversation is searching with this folder")
                self._run_locked()
        except RunStoppedError:
            self._set_state("stopped")
        except (SearchRefusedError, RunnerError, ConfigError) as error:
            self._fail(str(error))
        except Exception:
            logger.exception("the search failed")
            self._fail("the search failed on an unexpected error (the server's log has it)")
        finally:
            self.queue.close("the search ended")

    def _run_locked(self) -> None:
        parameters = self.home.parameter_store().load_run_parameters()
        options = RunOptions(window_only=True, lookback_days=1)
        # Never traced, whatever the user's environment says: the offers and the profile stay on
        # the machine but for the client's own model (docs/privacy.md).
        with open_sqlite_store(self.home.memory_path) as store, tracing_context(enabled=False):
            self.home.memory_path.chmod(0o600)
            result = run_watch_pass_with_parameters(
                parameters,
                options,
                llm=DelegatedLLMClient(self.queue),
                sinks=[],
                store=store,
                on_run_started=self._on_run_started,
                on_stage_progress=self._on_stage_progress,
                on_source_progress=self._on_source_progress,
                stop_requested=self._stop,
            )
        self._write_result(result)
        with self._lock:
            self.result = result
            self.progress.state = "finished"

    def _write_result(self, result: RunResult) -> None:
        path = self.home.last_search_path
        temporary = path.with_name(f"{path.name}.{os.getpid()}.tmp")
        temporary.write_text(result.model_dump_json(), encoding="utf-8")
        temporary.chmod(0o600)
        temporary.replace(path)

    def _on_run_started(self, run_id: str, started_at: datetime) -> None:
        with self._lock:
            self.run_id, self.started_at = run_id, started_at

    def _on_source_progress(self, progress: SourceProgress) -> None:
        if progress.node != "collect_offers":
            return
        text = {"started": "reading", "failed": "failed"}.get(
            progress.event, f"{progress.count} offers"
        )
        with self._lock:
            self.progress.sources[progress.source] = text

    def _on_stage_progress(self, stage: StageProgress) -> None:
        if stage.event != "finished" or stage.within is not None:
            return
        with self._lock:
            if stage.node == "pre_filter_offers":
                self.progress.to_judge = stage.counts.get("to_rate", 0)
                self.progress.excluded_by_code = stage.offers_by_status.get("excluded", 0)
                self.progress.state = "judging"
            elif stage.node == OFFER_NODE:
                self.progress.finished_offers.update(stage.offers_by_status)

    def _set_state(self, state: SearchState) -> None:
        with self._lock:
            self.progress.state = state

    def _fail(self, message: str) -> None:
        with self._lock:
            self.progress.state = "failed"
            self.progress.error = message


def read_last_result(home: Home) -> RunResult | None:
    """The result of the last search that ended in this folder, if any: none when it was written
    by a version whose result had another shape, as it is only the last report, which the next
    search writes again."""
    path = home.last_search_path
    if not path.exists():
        return None
    try:
        return RunResult.model_validate_json(path.read_text(encoding="utf-8"))
    except ValidationError:
        logger.warning("the last search's result has an older shape: it is left aside")
        return None
