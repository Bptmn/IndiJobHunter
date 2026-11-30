"""Pluggable output modules. Those the settings can name (`json_files`, `console`) register
themselves in `SINK_REGISTRY` when imported; `postgres_results` needs the database, so the API
builds it and adds it to its runs."""

from indijobhunter.sinks.base import SINK_REGISTRY, Sink, build_sinks, register_sink
from indijobhunter.sinks.console import ConsoleSink
from indijobhunter.sinks.json_files import JsonFilesSink, run_dir_for

__all__ = [
    "SINK_REGISTRY",
    "ConsoleSink",
    "JsonFilesSink",
    "Sink",
    "build_sinks",
    "register_sink",
    "run_dir_for",
]
