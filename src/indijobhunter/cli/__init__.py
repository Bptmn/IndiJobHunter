"""Command-line interface (Typer): validate the parameters, run a watch pass, collect a sample and
benchmark the models, show or generate the search keywords (the developers' and agents' tools,
over parameter files), serve the API and export its OpenAPI schema, and serve the MCP server.
"""

import json
import logging
import os
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Annotated, Any

import typer
from dotenv import find_dotenv, load_dotenv
from pydantic import Field, field_validator

from indijobhunter.analysis.search_keywords import generate_search_keywords
from indijobhunter.cli.run_progress import RunProgress
from indijobhunter.cli.stopping import report_stop_too_late, report_stopped_run, stop_on_ctrl_c
from indijobhunter.config.base import StrictModel
from indijobhunter.config.errors import ConfigError, ConfigIssue
from indijobhunter.config.keywords import GENERATED_BY_CLI, MAX_KEYWORDS, keywords_path_for
from indijobhunter.config.loader import load_yaml_model
from indijobhunter.config.parameter_store import FileParameterStore, profile_name_of
from indijobhunter.config.profile import Profile
from indijobhunter.config.settings import Settings
from indijobhunter.evals.benchmark import (
    Budget,
    benchmark_models,
    client_for,
    collect_sample,
    format_report,
    load_sample,
    offers_per_source,
    save_sample,
    settings_relevance,
)
from indijobhunter.graph.build import MAX_CONCURRENCY
from indijobhunter.graph.state import RunStoppedError
from indijobhunter.llm.client import LLMStepError, RoutedLLMClient
from indijobhunter.runner import (
    RunnerError,
    RunOptions,
    SinkError,
    check_model_credentials,
    check_profile_for_a_run,
    check_source_and_sink_options,
    run_watch_pass,
)
from indijobhunter.sources import build_sources

app = typer.Typer(help="IndiJobHunter: freelance mission watch agent.", no_args_is_help=True)

# The options most commands take.
ProfileFile = Annotated[Path, typer.Option("--profile", help="Profile YAML file.")]
SettingsFile = Annotated[Path, typer.Option("--settings", help="Settings YAML file.")]


@app.callback()
def main(context: typer.Context) -> None:
    """Load `.env` before any command runs: the one of the folder the command runs in, or of a
    folder above it (not of the installed package's folder, which differs in Docker). Not for
    `mcp`, which an AI client starts in whatever folder it works in: a `.env` there holds an
    app's keys and tracing, nothing the MCP server reads.

    A warning of a command (a site that refuses a request for now, a source that failed) shows
    under the step it happens in, marked: Python's last-resort handler prints it, as no command
    but `api` sets logging up, and `api` replaces it with its own format."""
    if context.invoked_subcommand != "mcp":
        load_dotenv(find_dotenv(usecwd=True))
    if logging.lastResort is not None:
        logging.lastResort.setFormatter(logging.Formatter("   ❗ %(message)s"))


def _profile_and_settings(profile: Path, settings: Path) -> tuple[Profile, Settings]:
    """The profile and the settings of the files a command is given."""
    store = FileParameterStore.of_profile_file(profile, settings)
    return store.load_profile(), store.load_settings()


def _keywords_file_missing(path: Path) -> ConfigError:
    issue = ConfigIssue(
        field="<file>",
        message=f"file not found: {path} (a source searches by keyword; write it, or generate it "
        "with: indijobhunter keywords --generate)",
    )
    return ConfigError(path, [issue])


@app.command("validate")
def validate_config_command(
    profile: ProfileFile,
    settings: SettingsFile,
) -> None:
    """Validate the profile, keywords and settings files and report every problem found."""
    errors: list[ConfigError] = []
    store = FileParameterStore(profile, settings)
    named = False
    loaded_profile = None
    try:
        profile_name_of(profile)
        named = True
        loaded_profile = store.load_profile()
        check_profile_for_a_run(loaded_profile)  # what a run needs that a file may lack
    except ConfigError as exc:
        errors.append(exc)
    try:
        loaded_settings = store.load_settings()
    except ConfigError as exc:
        errors.append(exc)
    else:
        searches_by_keyword = False
        try:
            check_source_and_sink_options(settings, loaded_settings)
        except ConfigError as exc:
            errors.append(exc)
        else:
            sources = build_sources(loaded_settings.sources)
            searches_by_keyword = any(source.supports_keywords for source in sources)
            for source in sources:
                source.close()  # built only to read what they search with
        # Checked whatever the sources and outputs gave, so every problem is reported at once.
        if named:
            try:
                if store.load_search_keywords() is None and searches_by_keyword:
                    errors.append(_keywords_file_missing(keywords_path_for(profile)))
            except ConfigError as exc:
                errors.append(exc)

    if errors or loaded_profile is None:
        for error in errors:
            typer.echo(str(error), err=True)
        raise typer.Exit(code=1)
    typer.echo(f"OK: profile '{store.profile_key}', keywords and settings are valid")


@app.command("run")
def run_watch_pass_command(
    profile: ProfileFile,
    settings: SettingsFile,
    source: Annotated[
        list[str] | None,
        typer.Option("--source", help="Only run this source (repeatable)."),
    ] = None,
    limit: Annotated[
        int | None,
        typer.Option(
            "--limit",
            min=1,
            help="Analyse at most N new offers with the LLM, the newest.",
        ),
    ] = None,
) -> None:
    """Run the agent once, from scratch (nothing known nor kept): collect, qualify, emit. Exit 2
    if a source failed, 1 on errors, 130 when Ctrl+C stopped it."""
    options = RunOptions(only_sources=source, limit=limit)

    def announce_run(run_id: str, _started_at: datetime) -> None:
        typer.echo(f"Run {run_id} started", err=True)

    progress = RunProgress()
    try:
        with stop_on_ctrl_c() as ctrl_c, progress.quieting_retries():
            summary = run_watch_pass(
                profile,
                settings,
                options,
                on_run_started=announce_run,
                on_stage_progress=ctrl_c.watching(progress.show),
                on_source_progress=progress.show_source,
                stop_requested=ctrl_c.stop,
            ).summary
    except (ConfigError, RunnerError, SinkError) as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(code=1) from exc
    except RunStoppedError as stopped:
        raise report_stopped_run(stopped) from stopped
    report_stop_too_late(ctrl_c)
    by_status = summary.offers_by_status
    typer.echo(
        f"Run {summary.run_id} done: {summary.already_seen_count} listed twice, "
        f"{summary.merged_count} merged, {by_status.get('qualified', 0)} qualified, "
        f"{by_status.get('excluded', 0)} excluded, "
        f"{by_status.get('error', 0)} errors, {len(summary.failed_sources)} failed sources, "
        f"${summary.total_cost_usd:.4f}"
    )
    if summary.failed_sources:
        raise typer.Exit(code=2)


def _format_usd(value: float | None) -> str:
    return "-" if value is None else f"${value:.4f}"


@app.command("collect-sample")
def collect_benchmark_sample_command(
    profile: ProfileFile,
    settings: SettingsFile,
    out: Annotated[Path, typer.Option("--out", help="JSONL file of the sample to write.")],
    keyword: Annotated[list[str], typer.Option("--keyword", help="Search keyword (repeatable).")],
    source: Annotated[
        list[str] | None, typer.Option("--source", help="Only this source (repeatable).")
    ] = None,
    days: Annotated[int, typer.Option("--days", min=1, help="Read this many days back.")] = 2,
    max_offers: Annotated[int, typer.Option("--max-offers", min=1)] = 120,
    seed: Annotated[int, typer.Option("--seed", help="Seed of the random draw.")] = 0,
) -> None:
    """Collect a benchmark sample from the sources, with no LLM call
    (`indijobhunter/evals/benchmark.py`)."""
    try:
        loaded_profile, loaded_settings = _profile_and_settings(profile, settings)
        sources = build_sources(loaded_settings.sources, only=source)
    except ConfigError as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(code=1) from exc
    since = datetime.now(UTC) - timedelta(days=days)
    try:
        sample, available = collect_sample(
            sources, loaded_profile, keyword, since, max_offers, seed
        )
    finally:
        for built_source in sources:  # not `source`: the option of the sources to read
            built_source.close()
    save_sample(sample, out)
    typer.echo(f"After the code filters: {available}")
    typer.echo(f"Sample of {len(sample)} offers written to {out}: {offers_per_source(sample)}")


ModelName = Annotated[str, Field(min_length=1)]  # an OpenRouter id


class BenchmarkModelsFile(StrictModel):
    """The models `benchmark-models` compares (`evals/benchmark-models.yaml`): the reference, the
    candidates of each LLM step, and those that need the JSON-schema format. Checked before any
    call: a step written as one name instead of a list would otherwise fail every candidate, once
    the reference's calls are paid."""

    reference: ModelName
    json_schema: list[ModelName] = Field(default_factory=list)
    relevance: list[ModelName] = Field(default_factory=list)
    extract: list[ModelName] = Field(default_factory=list)
    score: list[ModelName] = Field(default_factory=list)

    @field_validator("json_schema", "relevance", "extract", "score", mode="before")
    @classmethod
    def _an_empty_key_is_no_model(cls, value: Any) -> Any:
        return [] if value is None else value


@app.command("benchmark-models")
def benchmark_models_command(
    profile: ProfileFile,
    settings: SettingsFile,
    sample: Annotated[Path, typer.Option("--sample", help="JSONL file from collect-sample.")],
    models: Annotated[
        Path,
        typer.Option("--models", help="YAML file: the reference model and candidates per step."),
    ] = Path("evals/benchmark-models.yaml"),
    budget: Annotated[
        float, typer.Option("--budget", min=0.01, help="Most dollars to spend, then stop.")
    ] = 3.0,
    relevance_threshold: Annotated[
        int | None,
        typer.Option(
            "--relevance-threshold",
            min=0,
            max=10,
            help="Relevance threshold instead of the settings' one.",
        ),
    ] = None,
    max_relevant: Annotated[
        int,
        typer.Option("--max-relevant", min=1, help="Offers extraction and score are run on."),
    ] = 40,
    out: Annotated[Path | None, typer.Option("--out", help="JSON file of the full report.")] = None,
) -> None:
    """Compare models per LLM step with a reference model, under a budget
    (`indijobhunter/evals/benchmark.py`)."""
    try:
        loaded_profile, loaded_settings = _profile_and_settings(profile, settings)
        check_model_credentials(settings)
        choice = load_yaml_model(models, BenchmarkModelsFile)
        offers = load_sample(sample)  # an unreadable sample is an OSError or a ValueError
    except (ConfigError, OSError, ValueError) as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(code=1) from exc
    report = benchmark_models(
        offers,
        loaded_profile,
        settings_relevance(loaded_settings, relevance_threshold),
        choice.reference,
        {"relevance": choice.relevance, "extract": choice.extract, "score": choice.score},
        Budget(budget),
        max_workers=MAX_CONCURRENCY,
        client=lambda step, model: client_for(step, model, model in choice.json_schema),
        max_relevant=max_relevant,
    )
    if out is not None:
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(report.model_dump_json(indent=2), "utf-8")
    typer.echo(format_report(report))


@app.command("keywords")
def show_or_generate_keywords_command(
    profile: ProfileFile,
    settings: SettingsFile,
    generate: Annotated[
        bool,
        typer.Option(
            "--generate",
            help="Ask the LLM for keywords from the profile (one call) and write them to the "
            "profile's keywords file, to edit by hand; it also prints title words to exclude. "
            "Without it, the command shows the file.",
        ),
    ] = False,
    overwrite: Annotated[
        bool, typer.Option("--overwrite", help="With --generate, replace an existing file.")
    ] = False,
) -> None:
    """Show the profile's search keywords; --generate proposes a list written to its file."""
    path = keywords_path_for(profile)
    if not generate:
        try:
            store = FileParameterStore.of_profile_file(profile, settings)
            saved = store.load_search_keywords()
        except ConfigError as exc:
            typer.echo(str(exc), err=True)
            raise typer.Exit(code=1) from exc
        if saved is None:
            typer.echo(
                f"No keywords file yet: {path}. Write it by hand, or generate a first list "
                "with: indijobhunter keywords --generate"
            )
            return
        typer.echo(f"Keywords of {path}:")
        for keyword in saved:
            typer.echo(f"  {keyword}")
        return

    if path.exists() and not overwrite:
        typer.echo(f"{path} already exists: pass --overwrite to replace it.", err=True)
        raise typer.Exit(code=1)
    try:
        store = FileParameterStore.of_profile_file(profile, settings)
        loaded_profile, loaded_settings = store.load_profile(), store.load_settings()
        check_model_credentials(settings)
    except ConfigError as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(code=1) from exc
    llm = RoutedLLMClient(loaded_settings.models)
    metadata = {"profile_key": store.profile_key, "command": "keywords"}
    try:
        generated = generate_search_keywords(loaded_profile, llm, metadata)
    except LLMStepError as error:
        typer.echo(f"The keywords could not be generated: {error}; nothing was written.", err=True)
        typer.echo(f"Cost: {_format_usd(sum(c.cost_usd or 0.0 for c in error.costs))}", err=True)
        raise typer.Exit(code=1) from error
    if not generated.keywords:
        typer.echo("No usable keyword was generated; nothing was written.", err=True)
        typer.echo(f"Cost: {_format_usd(generated.cost.cost_usd)}", err=True)
        raise typer.Exit(code=1)
    # The most useful first: the file keeps as many as it may hold, the others are only shown.
    kept, left = generated.keywords[:MAX_KEYWORDS], generated.keywords[MAX_KEYWORDS:]
    store.save_search_keywords(kept, origin=GENERATED_BY_CLI)
    typer.echo(f"Keywords written to {path} (edit them freely):")
    for keyword in kept:
        typer.echo(f"  {keyword}")
    if left:
        typer.echo(f"Also proposed, past the {MAX_KEYWORDS} a file holds, to swap in by hand:")
        for keyword in left:
            typer.echo(f"  {keyword}")
    if generated.title_exclusions:
        # The profile file keeps its comments: the user adds those they want by hand.
        typer.echo(f"Title words to add to title_exclusions in {profile}, if you want them:")
        for term in generated.title_exclusions:
            typer.echo(f"  {term}")
    typer.echo(f"Rationale: {generated.rationale}")
    typer.echo(f"Cost: {_format_usd(generated.cost.cost_usd)}")


@app.command("openapi")
def export_openapi_command(
    out: Annotated[Path, typer.Option("--out", help="JSON file to write.")] = Path(
        "web/src/api/openapi.json"
    ),
) -> None:
    """Write the API's OpenAPI schema, from which the web interface generates its types."""
    from indijobhunter.api import ApiServices, create_app
    from indijobhunter.api.auth import AppPassword

    # Only the routes matter here: nothing is signed in nor read.
    services = ApiServices(
        password=AppPassword(b"", b""),
        parameters=None,  # type: ignore[arg-type]
        inbox=None,  # type: ignore[arg-type]
        delete_all_data=None,  # type: ignore[arg-type]
    )
    schema = create_app(services).openapi()
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(schema, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    typer.echo(f"Wrote {out}")


API_HOST = "127.0.0.1"  # the container listens on 0.0.0.0 behind the interface's proxy
# How long the API waits on SIGTERM for the requests it holds (a keyword generation, a LinkedIn
# import or an application draft waiting for its model) before it stops its three background
# tasks (`STOP_WAIT_SECONDS` each) and pauses its runs (`PAUSE_WAIT_SECONDS`): all of it under the
# compose file's stop grace period, so a run is paused rather than killed (tests/test_compose.py).
REQUEST_DRAIN_SECONDS = 30
# What the API needs from the environment (`.env`, or the deployment's variables).
API_ENVIRONMENT = ("INDIJOBHUNTER_DATABASE_URL", "INDIJOBHUNTER_APP_PASSWORD")
# The morning report's Resend key and addresses (personal, so never in the settings file).
HEALTH_REPORT_ENVIRONMENT = (
    "RESEND_API_KEY",
    "INDIJOBHUNTER_REPORT_SENDER",
    "INDIJOBHUNTER_REPORT_RECIPIENT",
)


def _langsmith_project_url() -> str | None:
    """The LangSmith project page the offers' trace links open (optional): its address as the
    browser shows it, `https://<region>.smith.langchain.com/o/<org>/projects/p/<project>`."""
    url = os.environ.get("INDIJOBHUNTER_LANGSMITH_PROJECT_URL", "").strip()
    if not url:
        return None
    if not url.startswith("https://") or "/projects/p/" not in url:
        typer.echo(
            "INDIJOBHUNTER_LANGSMITH_PROJECT_URL: the project's address in LangSmith, "
            "https://.../o/<org>/projects/p/<project>",
            err=True,
        )
        raise typer.Exit(code=1)
    return url


@app.command("mcp")
def serve_mcp_command() -> None:
    """Serve the MCP server over stdio, for an AI client (Claude Code, Codex, Claude Desktop): the
    day's search on this machine, its AI steps answered by the client's model, its profile and
    memory in INDIJOBHUNTER_HOME (~/.indijobhunter by default); see docs/mcp-server.md.
    """
    # Stdout carries the protocol: every message of the process goes to stderr, which the client
    # keeps as the server's log.
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(name)s: %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)

    from indijobhunter.mcp_server.server import run_server  # the protocol's stack, here only

    run_server()


@app.command("api")
def serve_api_command(
    port: Annotated[int, typer.Option("--port", help="Port to listen on.")] = 8000,
    host: Annotated[str, typer.Option("--host", help="Address to listen on.")] = API_HOST,
) -> None:
    """Serve the HTTP API for the web interface, behind its address: every request signed in with
    the app's password, the parameters, the settings and the results in the database, whose schema
    it brings up to date first.

    Reads INDIJOBHUNTER_DATABASE_URL and INDIJOBHUNTER_APP_PASSWORD (15 characters at least) from
    the environment; when set, INDIJOBHUNTER_LANGSMITH_PROJECT_URL (the offers' links to their
    traces), RESEND_API_KEY with INDIJOBHUNTER_REPORT_SENDER and INDIJOBHUNTER_REPORT_RECIPIENT
    (the morning report), and INDIJOBHUNTER_DEMO (a demo instance, open to anyone on synthetic
    data written again every hour); see docs/deployment.md.
    """
    import uvicorn  # imported here: the other commands do not need the web stack

    # The process's own messages (daily runs started or skipped, runs finished or failed) go to
    # the deployment's logs; the HTTP client logs every request, which would drown them.
    logging.basicConfig(level=logging.INFO, format="%(levelname)s:     %(name)s: %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)

    import psycopg

    from indijobhunter.api import ApiServices, create_app
    from indijobhunter.api.auth import AppPassword, WeakPassword
    from indijobhunter.api.data_reset import delete_all_data
    from indijobhunter.api.demo import (
        DemoReset,
        DemoSettingError,
        demo_mode_of,
        holds_data_a_demo_did_not_write,
        reset_demo,
        secrets_set,
    )
    from indijobhunter.api.health_report import build_health_reporter
    from indijobhunter.api.limits import REQUESTS_PER_MINUTE
    from indijobhunter.api.offer_retention import OfferRetention, delete_old_offers
    from indijobhunter.api.run_manager import RunManager
    from indijobhunter.api.run_recovery import PostgresUnfinishedRuns, RunRecovery
    from indijobhunter.api.scheduler import DailyRunScheduler
    from indijobhunter.config.postgres_parameter_store import PostgresParameterStore
    from indijobhunter.database import DatabaseNewerThanCodeError, apply_migrations
    from indijobhunter.memory_backends import checkpointed_runs, delete_checkpoints_except
    from indijobhunter.reporting.inbox import PostgresInbox
    from indijobhunter.sinks.postgres_results import PostgresResultsSink

    missing = [name for name in API_ENVIRONMENT if not os.environ.get(name)]
    if missing:
        typer.echo(f"the API needs {', '.join(missing)} in the environment", err=True)
        raise typer.Exit(code=1)
    try:
        password = AppPassword.of(os.environ["INDIJOBHUNTER_APP_PASSWORD"])
    except WeakPassword as exc:
        typer.echo(f"INDIJOBHUNTER_APP_PASSWORD: {exc}", err=True)
        raise typer.Exit(code=1) from exc
    # Every check of the environment before the database is touched.
    langsmith_project_url = _langsmith_project_url()
    try:
        demo = demo_mode_of(os.environ)
    except DemoSettingError as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(code=1) from exc
    if demo and (refused := secrets_set(os.environ)):
        # A demo is open to anyone: whatever these give would serve every visitor.
        typer.echo(
            f"A demo opens the app to anyone, so it starts without {', '.join(refused)}",
            err=True,
        )
        raise typer.Exit(code=1)
    database_url = os.environ["INDIJOBHUNTER_DATABASE_URL"]
    try:
        for name in apply_migrations(database_url):
            typer.echo(f"Applied the migration {name}")
    except psycopg.Error as exc:
        # Before listening: an API without its schema would only answer errors.
        typer.echo(f"The database's schema could not be brought up to date: {exc}", err=True)
        raise typer.Exit(code=1) from exc
    except DatabaseNewerThanCodeError as exc:
        typer.echo(f"The API does not start: {exc}.", err=True)
        raise typer.Exit(code=1) from exc
    if demo and holds_data_a_demo_did_not_write(database_url):
        # Its first reset would delete them: an install switched to a demo by mistake.
        typer.echo(
            "A demo replaces whatever its database holds, and this one holds a profile, runs or"
            " offers a demo did not write: give the demo a database of its own",
            err=True,
        )
        raise typer.Exit(code=1)
    parameters = PostgresParameterStore(database_url)
    inbox = PostgresInbox(database_url)

    runs = RunManager()
    health_reporter = None
    report_environment = [os.environ.get(name, "").strip() for name in HEALTH_REPORT_ENVIRONMENT]
    if all(report_environment):
        resend_api_key, sender_address, recipient = report_environment
        health_reporter = build_health_reporter(
            resend_api_key=resend_api_key,
            sender_address=sender_address,
            recipient=recipient,
            database_url=database_url,
            time_zone=lambda: parameters.load_settings().time_zone_in_force,
        )
    else:
        typer.echo(f"No morning report: set {', '.join(HEALTH_REPORT_ENVIRONMENT)} to send it")
    services = ApiServices(
        password=password,
        parameters=parameters,
        results_sink=lambda: PostgresResultsSink(database_url, "manual"),
        langsmith_project_url=langsmith_project_url,
        inbox=inbox,
        runs=runs,
        run_recovery=RunRecovery(
            unfinished_runs=PostgresUnfinishedRuns(database_url),
            runs=runs,
            parameters=parameters,
            results_for_run=lambda trigger: PostgresResultsSink(database_url, trigger),
            checkpointed_runs=checkpointed_runs,
            delete_checkpoints_except=delete_checkpoints_except,
        ),
        scheduler=DailyRunScheduler(
            parameters=parameters,
            results=lambda: PostgresResultsSink(database_url, "scheduled"),
            run_log=inbox,
            runs=runs,
        ),
        health_reporter=health_reporter,
        offer_retention=OfferRetention(lambda days: delete_old_offers(database_url, days)),
        delete_all_data=lambda: delete_all_data(database_url),
        demo=demo,
        demo_reset=DemoReset(
            lambda: runs.delete_all_data_while_idle(lambda: reset_demo(database_url))
        )
        if demo
        else None,
    )
    if demo:
        typer.echo("Demo: open to anyone, its synthetic data written again at start and every hour")
    typer.echo(f"API on http://{host}:{port}")
    app_ = create_app(services, REQUESTS_PER_MINUTE)
    uvicorn.run(app_, host=host, port=port, timeout_graceful_shutdown=REQUEST_DRAIN_SECONDS)
