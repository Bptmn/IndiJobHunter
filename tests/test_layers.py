"""The layers of `docs/codebase.md`, checked on the imports of every module of the package.

The core (the run graph and its steps) knows only interfaces: it never imports a source or an
output module, a storage backend, the assembly or an entry point. Modules (sources, outputs, the
model client) never import the core, memory or each other. A failing test names the module and
the import that crosses a layer.
"""

import ast
from pathlib import Path

import pytest

PACKAGE = Path(__file__).parent.parent / "src" / "indijobhunter"

CORE = ("graph", "analysis", "domain", "dedup", "memory")
ASSEMBLY = (
    "runner",
    "memory_backends",
    "database",
    "config.parameter_store",
    "config.postgres_parameter_store",
)
ENTRY_POINTS = ("cli", "api", "mcp_server")
TOOLS = ("evals", "reporting")
# The contracts of the module families: what the core may know of them.
CONTRACTS = ("sources", "sources.base", "sinks", "sinks.base", "llm.client")


def _modules() -> dict[str, set[str]]:
    """Every module of the package (dotted name below `indijobhunter`) and what it imports."""
    imports: dict[str, set[str]] = {}
    for path in PACKAGE.rglob("*.py"):
        parts = path.relative_to(PACKAGE).with_suffix("").parts
        name = ".".join(p for p in parts if p != "__init__")
        found: set[str] = set()
        for node in ast.walk(ast.parse(path.read_text("utf-8"))):
            if isinstance(node, ast.Import):
                found.update(alias.name for alias in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
                found.add(node.module)
        imports[name] = found
    return imports


MODULES = _modules()


def _in(name: str, layers: tuple[str, ...]) -> bool:
    return any(name == layer or name.startswith(f"{layer}.") for layer in layers)


def _internal(imported: str) -> str | None:
    prefix = "indijobhunter."
    return imported.removeprefix(prefix) if imported.startswith(prefix) else None


def _crossings(module: str, forbidden: tuple[str, ...], allowed: tuple[str, ...] = ()) -> list[str]:
    return sorted(
        imported
        for imported in MODULES[module]
        if (target := _internal(imported)) is not None
        and _in(target, forbidden)
        and target not in allowed
    )


def _modules_in(layers: tuple[str, ...]) -> list[str]:
    return sorted(name for name in MODULES if _in(name, layers))


@pytest.mark.parametrize("module", _modules_in(CORE))
def test_the_core_knows_only_interfaces(module: str) -> None:
    forbidden = ("sources", "sinks", "llm", *ASSEMBLY, *ENTRY_POINTS, *TOOLS)
    assert _crossings(module, forbidden, allowed=CONTRACTS) == []
    external = {
        "httpx",
        "fastapi",
        "psycopg",
        "langgraph.store.postgres",
    }
    assert sorted(MODULES[module] & external) == [], "no network nor storage backend in the core"


@pytest.mark.parametrize("module", _modules_in(("sources",)))
def test_source_modules_know_neither_the_core_nor_other_modules(module: str) -> None:
    forbidden = (*CORE[:2], "memory", "llm", "sinks", *ASSEMBLY, *ENTRY_POINTS, *TOOLS)
    assert _crossings(module, forbidden) == []
    assert not any(imported.startswith("langgraph") for imported in MODULES[module])


@pytest.mark.parametrize("module", _modules_in(("sinks", "llm")))
def test_output_and_model_modules_know_neither_the_core_nor_other_modules(module: str) -> None:
    other = "llm" if module.startswith("sinks") else "sinks"
    forbidden = (*CORE[:2], "memory", "sources", other, *ASSEMBLY, *ENTRY_POINTS, *TOOLS)
    assert _crossings(module, forbidden) == []


@pytest.mark.parametrize("module", sorted(MODULES))
def test_only_entry_points_know_entry_points(module: str) -> None:
    if _in(module, ENTRY_POINTS):
        return
    assert _crossings(module, ENTRY_POINTS) == []


def test_the_layers_cover_every_module() -> None:
    known = (*CORE, "sources", "sinks", "llm", "config", *ASSEMBLY, *ENTRY_POINTS, *TOOLS)
    assert [name for name in MODULES if name and not _in(name, known)] == []
