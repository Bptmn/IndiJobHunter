"""Ctrl+C during a CLI run: the first press stops the run at its next step, as a stop from the
interface does; the second quits at once.

Left to Python, Ctrl+C raises `KeyboardInterrupt` inside LangGraph's stream, whose executor waits
for every branch going to end before the exception leaves it, and Python then waits for its
threads: the run goes on reading pages and calling paid models for as long as its offers take,
for results it then never writes. The first press sets the run's stop
signal instead, which every step and branch checks before it starts
(`RunContext.raise_if_stopped_or_paused`), and a source reading its site at its next request or
wait: what is going ends (each offer's current step), nothing else starts, and the run writes
nothing, unless it was already writing its results. A second press ends the process at once,
without waiting for any thread: nothing a CLI run writes is left half-written by that (each output
file is replaced whole, and its memory is in RAM).
"""

import os
import signal
import sys
import threading
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from types import FrameType

import typer

from indijobhunter.graph.state import RunStoppedError
from indijobhunter.runner import StageProgress

# The exit code of a program the user interrupted (128 + SIGINT), as shells give it.
INTERRUPTED_EXIT_CODE = 130
# The run's last step (`docs/run-graph.md`): it writes the results and memory, which a stop asked
# for once it started no longer prevents.
WRITING_STEP = "emit_and_commit"


class CtrlC:
    """What Ctrl+C does to the run it watches: `stop` is the run's stop signal."""

    def __init__(self) -> None:
        self.stop = threading.Event()
        self._writing = False  # the run has reached its last step

    def watching(self, show: Callable[[StageProgress], None]) -> Callable[[StageProgress], None]:
        """`show`, noting first whether the run has started writing its results, so a press then
        says the run ends once they are written."""

        def note_then_show(progress: StageProgress) -> None:
            if progress.node == WRITING_STEP and progress.event == "started":
                self._writing = True
            show(progress)

        return note_then_show

    def press(self, signum: int, frame: FrameType | None) -> None:  # noqa: ARG002
        """A press of Ctrl+C: the first asks the run to stop, the second quits at once."""
        if self.stop.is_set():
            typer.echo(
                "Quitting now: what the run already wrote stays, and the next run reads the rest "
                "again.",
                err=True,
            )
            sys.stdout.flush()
            sys.stderr.flush()
            os._exit(INTERRUPTED_EXIT_CODE)  # no thread waited for: the point of a second press
        self.stop.set()
        if self._writing:
            message = "The run is writing its results: it ends once they are written."
        else:
            message = (
                "Stopping: each source ends at its next request, each offer ends its current "
                "step, and nothing else starts."
            )
        typer.echo(f"{message} Ctrl+C again to quit at once.", err=True)


@contextmanager
def stop_on_ctrl_c() -> Iterator[CtrlC]:
    """Ctrl+C handled as `CtrlC` says while the block runs; Python's own handler back after."""
    ctrl_c = CtrlC()
    previous = signal.signal(signal.SIGINT, ctrl_c.press)
    try:
        yield ctrl_c
    finally:
        signal.signal(signal.SIGINT, previous)


def report_stopped_run(stopped: RunStoppedError) -> typer.Exit:
    """Say that the run stopped and what it cost, and return the exit to raise: code 130."""
    typer.echo(
        f"Run stopped: no result written; its AI calls cost ${stopped.cost_usd:.4f}.",
        err=True,
    )
    return typer.Exit(code=INTERRUPTED_EXIT_CODE)


def report_stop_too_late(ctrl_c: CtrlC) -> None:
    """Say so when the run was asked to stop once it was writing its results, which it kept."""
    if ctrl_c.stop.is_set():
        typer.echo("Asked to stop as the run was writing its results: they are written.", err=True)
