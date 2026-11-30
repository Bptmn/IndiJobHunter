"""Pluggable sources. Every module of this package is imported here, and a source module registers
itself in `SOURCE_REGISTRY`: adding a source is adding a module, removing one is deleting it (or
`enabled: false` in the settings)."""

import importlib
import pkgutil

from indijobhunter.sources.base import (
    SOURCE_REGISTRY,
    BaseSource,
    FetchResult,
    SearchRequest,
    SearchScope,
    Source,
    SourceError,
    SourceOptions,
    SourceSpec,
    build_sources,
    register_source,
)

for _module in pkgutil.iter_modules(__path__):
    importlib.import_module(f"{__name__}.{_module.name}")

__all__ = [
    "SOURCE_REGISTRY",
    "BaseSource",
    "FetchResult",
    "SearchRequest",
    "SearchScope",
    "Source",
    "SourceError",
    "SourceOptions",
    "SourceSpec",
    "build_sources",
    "register_source",
]
