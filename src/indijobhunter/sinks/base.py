"""Output sink contract and registry: a sink consumes the canonical typed events of a run."""

from collections.abc import Callable
from pathlib import Path
from typing import Protocol

from indijobhunter.config.errors import ConfigError, ConfigIssue
from indijobhunter.config.settings import Settings
from indijobhunter.domain.output import Event, OfferEvent, RunSummary

_SETTINGS_PATH = "settings"


class Sink(Protocol):
    """An output module: receives the events and summary of each run, before memory is
    committed."""

    name: str

    def emit(self, events: list[Event], summary: RunSummary) -> None:
        """Deliver the events of a finished run. Delivery is at-least-once: emit may be repeated."""
        ...

    def emit_offer(self, event: OfferEvent) -> None:
        """Take an offer qualified while the run goes, so it can show at once (a dry run's are
        not given). `emit` delivers it again with the run's results, merged sources included: a
        failure here is only logged."""
        ...


SinkFactory = Callable[[Settings], Sink]

SINK_REGISTRY: dict[str, SinkFactory] = {}


def register_sink(name: str, factory: SinkFactory) -> None:
    SINK_REGISTRY[name] = factory


def build_sinks(
    names: list[str],
    settings: Settings,
    *,
    registry: dict[str, SinkFactory] = SINK_REGISTRY,
) -> list[Sink]:
    """Instantiate the named sinks in order; every unknown name is reported as `sinks.<index>`."""
    issues: list[ConfigIssue] = []
    built: list[Sink] = []
    for index, name in enumerate(names):
        factory = registry.get(name)
        if factory is None:
            known = ", ".join(sorted(registry)) or "none"
            issues.append(
                ConfigIssue(
                    field=f"sinks.{index}", message=f"unknown sink '{name}' (known: {known})"
                )
            )
            continue
        built.append(factory(settings))
    if issues:
        raise ConfigError(Path(_SETTINGS_PATH), issues)
    return built
