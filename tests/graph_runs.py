"""Running the run graph in tests: offers of two fake sources, the run's context around them and
what the run emitted. Shared by the graph's tests, the triage summary's and those of a run taken
up after a restart."""

import itertools
import threading
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from fakes import REALISTIC_KEYWORDS, FakeSink, FakeSource, ScriptedLLM, realistic_llm

from indijobhunter.config.profile import Profile
from indijobhunter.config.settings import Settings
from indijobhunter.domain.items import RawItem, RemotePolicy, SourceFacts
from indijobhunter.domain.output import MAX_LOOKBACK_DAYS, Event, RunCompletedEvent, RunSummary
from indijobhunter.graph.build import build_run_config
from indijobhunter.graph.state import RunContext
from indijobhunter.sources.base import Source

STARTED_AT = datetime(2026, 10, 21, 8, 0, tzinfo=UTC)
FW = "https://www.free-work.com"
AGENTS_SLUG = "ingenieur-ia-agents-acme"
PROFILE_KEY = "test-profile"

_REMOTE_POLICIES = {
    "full": RemotePolicy.FULL_REMOTE,
    "partial": RemotePolicy.HYBRID,
    "none": RemotePolicy.ONSITE,
}


def hours_before_start(hours: int) -> datetime:
    return STARTED_AT - timedelta(hours=hours)


def fw_item(
    native_id: str,
    title: str,
    company: str | None,
    slug: str,
    hours_ago: int,
    remote_mode: str = "full",
    keywords: list[str] | None = None,
) -> RawItem:
    """An offer of the Free-Work source, which searches by keyword."""
    return RawItem(
        source="free_work",
        native_id=native_id,
        url=f"{FW}/fr/tech-it/job-mission/ingenieur-ia/{slug}",
        published_at=hours_before_start(hours_ago),
        title=title,
        text=f"{title}. Mission longue.",
        facts=SourceFacts(
            remote_policy=_REMOTE_POLICIES[remote_mode], company=company, skills=["Python"]
        ),
        keywords=keywords or [],
    )


def other_item(
    native_id: str, title: str, company: str, hours_ago: int, url: str | None = None
) -> RawItem:
    """An offer of the second, generic source (no keyword search)."""
    return RawItem(
        source="other_source",
        native_id=native_id,
        url=url,
        published_at=hours_before_start(hours_ago),
        title=title,
        text=f"{title}. Mission longue.",
        facts=SourceFacts(company=company),
    )


def standard_sources() -> dict[str, FakeSource]:
    """Free-Work's three offers and the generic source's two, one of them a copy of Free-Work's
    agents offer under a tracked address."""
    free_work = FakeSource(
        "free_work",
        [
            fw_item(
                "101", "Ingénieur IA Agents", "ACME", AGENTS_SLUG, 30, keywords=["agents IA", "RAG"]
            ),
            fw_item(
                "102",
                "Dev Hybride Paris",
                "Initech",
                "dev-hybride-paris",
                29,
                "partial",
                keywords=["agents IA"],
            ),
            fw_item("103", "Technicien Support N1", "Hooli", "technicien-support-n1", 28),
        ],
        supports_keywords=True,
    )
    other = FakeSource(
        "other_source",
        [
            other_item(
                "o1",
                "Ingénieur IA Agents",
                "ACME",
                hours_ago=10,
                url=f"{FW}/fr/tech-it/ingenieur-ia/job-mission/{AGENTS_SLUG}?utm_source=alert",
            ),
            other_item(
                "o2",
                "Développeur Python RAG",
                "Globex",
                hours_ago=9,
                url="https://jobs.example.test/rag-42",
            ),
        ],
    )
    return {"free_work": free_work, "other_source": other}


def run_context(
    profile: Profile,
    settings: Settings,
    sources: dict[str, FakeSource] | dict[str, Source],
    *,
    llm: ScriptedLLM | None = None,
    sinks: list[FakeSink] | None = None,
    dry_run: bool = False,
    limit: int | None = None,
    keywords: list[str] | None = None,
    lookback_days: int = MAX_LOOKBACK_DAYS,
) -> RunContext:
    """A run of `profile` over `sources`. It reads a week back by default: the offers of these
    runs date up to a few days back, and a week's window reads them all, where a run's own default
    (the last day) would leave most out."""
    return RunContext(
        profile_key=PROFILE_KEY,
        profile=profile,
        settings=settings,
        search_keywords=list(REALISTIC_KEYWORDS if keywords is None else keywords),
        run_id=str(uuid.uuid4()),
        started_at=STARTED_AT,
        llm=llm or realistic_llm(profile),
        sources=dict(sources),
        sinks=list(sinks) if sinks is not None else [FakeSink()],
        dry_run=dry_run,
        limit=limit,
        lookback_days=lookback_days,
    )


def run(graph: Any, ctx: RunContext) -> dict[str, Any]:
    return graph.invoke({}, config=build_run_config(), context=ctx)


def emitted_events(ctx: RunContext) -> list[Event]:
    """The events of the run's last emission to its first output, a `FakeSink`."""
    sink = ctx.sinks[0]
    assert isinstance(sink, FakeSink)
    events, _ = sink.emitted[-1]
    return events


def run_summary(events: list[Event]) -> RunSummary:
    (completed,) = [e for e in events if isinstance(e, RunCompletedEvent)]
    return completed.summary


def new_offers_source(count: int) -> FakeSource:
    """Free-Work listing `count` offers that are all new, all relevant and different enough never
    to be merged."""
    published = datetime.now(UTC) - timedelta(hours=3)
    titles = ["Agents", "RAG", "LangGraph", "Pipelines", "Evaluation", "Retrieval"]
    items = [
        RawItem(
            source="free_work",
            native_id=str(1000 + index),
            url=f"{FW}/fr/tech-it/job-mission/mission-{index}",
            published_at=published - timedelta(minutes=index),
            title=f"Ingénieur IA {titles[index % len(titles)]} {chr(65 + index)}",
            text="Mission longue en Python.",
            facts=SourceFacts(
                remote_policy=RemotePolicy.FULL_REMOTE, company=f"Client {chr(65 + index)}"
            ),
        )
        for index in range(count)
    ]
    return FakeSource("free_work", items, supports_keywords=True)


def llm_pausing_at_extraction(
    profile: Profile, pause: threading.Event | None, at: int
) -> ScriptedLLM:
    """The scripted model, asking the run to pause (as SIGTERM does, while branches are going)
    at its `at`-th extraction, one per offer qualified."""
    llm = realistic_llm(profile)
    extract = llm.handlers["extract"]
    extractions = itertools.count(1)  # counted atomically: the branches run in parallel

    def extract_then_pause(schema: Any, messages: Any) -> Any:
        if next(extractions) == at and pause is not None:
            pause.set()
        return extract(schema, messages)

    llm.handlers["extract"] = extract_then_pause
    return llm
