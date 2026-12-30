"""`console` sink: the run's result in the terminal, for a person to read: the offers kept, why
the others went, failed sources, what each keyword found, the cost."""

import re
from collections import Counter

from rich import box
from rich.console import Console
from rich.table import Table
from rich.text import Text

from indijobhunter.domain.items import RemotePolicy
from indijobhunter.domain.output import Event, FilterStage, OfferEvent, QualifiedOffer, RunSummary
from indijobhunter.sinks.base import register_sink

# Terminal control characters (C0 but tab and newline, DEL, C1): Rich drops only a few, and an
# escape sequence in a site's text would drive the terminal (a link shown as other text, lines
# erased, its title or clipboard set).
_CONTROL_CHARACTERS = re.compile(r"[\x00-\x08\x0b-\x1f\x7f-\x9f]")


def _printable(text: str) -> str:
    """Text from a third party (a site, or the AI's reading of one) without terminal controls."""
    return _CONTROL_CHARACTERS.sub("", text)


def _score_value(offer: QualifiedOffer) -> int:
    return offer.score.score if offer.score else 0


def _format_daily_rate(offer: QualifiedOffer) -> str:
    extracted = offer.extracted
    if extracted is None:
        return "-"
    low, high = extracted.daily_rate_min, extracted.daily_rate_max
    if low is None and high is None:
        return "-"
    if low is None or high is None or low == high:
        rate = f"{high if low is None else low:g}"
    else:
        rate = f"{low:g}-{high:g}"
    currency = extracted.daily_rate_currency
    return rate if currency in (None, "EUR") else f"{rate} {currency}"


def _format_work_mode(offer: QualifiedOffer) -> str:
    if offer.extracted is None:
        return "-"
    return WORK_MODE_NAMES[offer.extracted.work_mode.remote_policy]


# Why an offer was left out, in a person's words: each filter stage (`FilterStage`), then the
# work-mode filter's reasons (`analysis/work_mode.py`), the codes a stage alone does not explain.
STAGE_REASONS = {
    FilterStage.CLOSED: "no longer takes applications",
    FilterStage.TITLE: "a title word you exclude",
    FilterStage.LANGUAGE: "written in a language you do not work in",
    FilterStage.RELEVANCE: "off-topic for your profile (AI)",
    FilterStage.WORK_MODE: "a work mode or place you do not accept",
    FilterStage.CONTRACT: "a contract you do not take",
    FilterStage.BUDGET: "a budget under your minimum",
    FilterStage.DAILY_RATE: "a daily rate under your minimum",
    FilterStage.DURATION: "a duration outside yours",
    FilterStage.TIME_ZONE: "a time zone too far from yours",
    FilterStage.FIXED_PRICE_RATE: "a fixed price under your daily rate for its work",
    FilterStage.SCORE: "a score too low to keep",
}
WORK_MODE_REASONS = {
    "work_mode_not_accepted": "a work mode you do not accept",
    "remote_region_not_accepted": "remote from a region you are not in",
    "country_not_accepted": "outside the countries you search",
    "outside_home_area": "hybrid or on site, too far from your home",
}
WORK_MODE_NAMES = {
    RemotePolicy.FULL_REMOTE: "Full remote",
    RemotePolicy.HYBRID: "Hybrid",
    RemotePolicy.ONSITE: "On site",
    RemotePolicy.UNKNOWN: "-",
}
# The steps billed, in the run's order, as a person names them (`RunSummary.cost_by_step`).
STEP_NAMES = {
    "triage_summary": "triage",
    "relevance": "relevance",
    "extract": "extraction",
    "effort": "fixed-price work",
    "score": "score",
}
INDENT = "   "


def _exclusion_reasons(offer: QualifiedOffer) -> list[str]:
    if offer.work_mode is not None and offer.work_mode.reasons:
        return [WORK_MODE_REASONS.get(reason, reason) for reason in offer.work_mode.reasons]
    if offer.title_exclusion is not None:
        return [f"the title word {offer.title_exclusion}"]
    if offer.offer_language is not None:
        return [f"written in a language you do not work in ({offer.offer_language})"]
    if offer.excluded_at == FilterStage.CONTRACT and offer.extracted is not None:
        return [f"a contract you do not take ({', '.join(offer.extracted.contract_types)})"]
    return [STAGE_REASONS[offer.excluded_at] if offer.excluded_at else "unknown"]


def _offers_table(offers: list[QualifiedOffer]) -> Table:
    table = Table(box=box.SIMPLE_HEAD, show_edge=False, pad_edge=False)
    table.add_column("Score", justify="right", style="bold")
    table.add_column("Title", overflow="fold")
    table.add_column("Client", overflow="fold")
    table.add_column("Rate/day", justify="right")
    table.add_column("Work mode")
    table.add_column("Link", overflow="fold")
    for offer in offers:
        # Offer fields come from third parties: `Text` keeps them literal, so a title such as
        # "Dev [/remote]" is not read as Rich markup (an unmatched closing tag would raise), and
        # `_printable` drops the terminal controls they may carry.
        table.add_row(
            str(_score_value(offer)),
            Text(_printable(offer.title)),
            Text(_printable(offer.extracted.client or "-" if offer.extracted else "-")),
            _format_daily_rate(offer),
            _format_work_mode(offer),
            Text(_printable(next(iter(offer.urls_by_source.values()), "-"))),
        )
    return table


def _keywords_table(summary: RunSummary) -> Table:
    """Per keyword, what it kept and found on each source that searched with it."""
    sources = list(summary.keywords_by_source)
    table = Table(box=box.SIMPLE_HEAD, show_edge=False, pad_edge=False)
    table.add_column("Keyword", overflow="fold")
    for source in sources:
        table.add_column(source, justify="right")
    for keyword in summary.search_keywords:
        cells = []
        for source in sources:
            found = summary.keywords_by_source[source].get(keyword)
            cells.append(f"{found.qualified} / {found.found}" if found else "-")
        # A keyword is free text and may contain square brackets: `Text` keeps it literal.
        table.add_row(Text(keyword), *cells)
    return table


def _left_out_reasons(excluded: list[QualifiedOffer], summary: RunSummary) -> Counter[str]:
    """Why each collected offer that was not kept went: excluded with its reason, listed twice by
    its source (a CLI run's memory starts empty), merged, or beyond a limited run's limit (what
    remains once the others are counted)."""
    reasons = Counter(r for offer in excluded for r in _exclusion_reasons(offer))
    if summary.already_seen_count:
        reasons["listed twice by its source"] = summary.already_seen_count
    if summary.merged_count:
        reasons["the same mission as another offer (merged)"] = summary.merged_count
    collected = sum(summary.items_by_source.values())
    new = sum(summary.offers_by_status.values())
    beyond = collected - summary.already_seen_count - summary.merged_count - new
    if summary.dry_run and beyond > 0:
        # The limit is what reached the AI: the new offers less those the code filters stopped.
        sent = new - sum(summary.stopped_by_step.get("pre_filter_offers", {}).values())
        offers = "offer" if sent == 1 else "offers"
        reasons[f"not analysed: beyond the run's limit of {sent} {offers} sent to the AI"] = beyond
    return reasons


class ConsoleSink:
    name = "console"

    def __init__(self, console: Console | None = None) -> None:
        self.console = console or Console()

    def emit_offer(self, event: OfferEvent) -> None:
        """Print one line for an offer qualified while the run goes; the table comes at the end."""
        offer = event.offer
        sources = ", ".join(offer.sources)
        self.console.print(
            f"{INDENT}⭐ {_score_value(offer)}  {_printable(offer.title)} · {sources}", markup=False
        )

    def emit(self, events: list[Event], summary: RunSummary) -> None:
        """Print the run's result for a person: the offers kept, best score first, why the others
        went, what each keyword found, then the cost."""
        offers: dict[str, OfferEvent] = {}
        for event in events:
            if isinstance(event, OfferEvent):
                offers[event.offer.offer_id] = event

        qualified = [e.offer for e in offers.values() if e.type == "offer_qualified"]
        excluded = [e.offer for e in offers.values() if e.type == "offer_excluded"]
        errored = [e.offer for e in offers.values() if e.type == "offer_error"]
        qualified.sort(key=_score_value, reverse=True)

        out = self.console
        collected = sum(summary.items_by_source.values())
        out.print()
        out.rule(characters="━", style="dim")
        if qualified:
            kept = "1 offer kept" if len(qualified) == 1 else f"{len(qualified)} offers kept"
            out.print(f"[bold]✅ {kept}[/bold] out of {collected} collected")
        else:
            out.print(f"[bold]🔍 No offer kept[/bold] out of {collected} collected")
        if qualified:
            out.print()
            out.print(_offers_table(qualified))

        reasons = _left_out_reasons(excluded, summary)
        if reasons:
            out.print()
            out.print("[bold]📋 Why the others were left out[/bold]")
            width = len(str(max(reasons.values())))
            for reason, count in reasons.most_common():
                # Markup is off: a reason may name a title word of the profile, free text.
                out.print(f"{INDENT}{count:>{width}}  {reason}", markup=False)
            # Nothing kept, and most offers went on one of the profile's rules: say which, as
            # the reason to change when a first try keeps nothing.
            rules = Counter(r for offer in excluded for r in _exclusion_reasons(offer))
            if not qualified and rules:
                top, count = rules.most_common(1)[0]
                out.print()
                out.print(
                    f"💡 The most frequent reason: {top} ({count} of {collected}). Your criteria "
                    f"are in your profile, {summary.profile_key}.profile.yaml, and your keywords "
                    "beside it: widen them if they are too strict.",
                    markup=False,
                )

        if errored:
            out.print()
            out.print(
                "[bold red]❗ Offers in error[/bold red]: not recorded as seen, retried next run"
            )
            for offer in errored:
                error = offer.error or "unknown error"
                out.print(f"{INDENT}{_printable(offer.title)}: {_printable(error)}", markup=False)
        failures = [e for e in events if e.type == "source_failed"]
        if failures:
            out.print()
            out.print("[bold red]❗ Sources that failed[/bold red]")
            for failure in failures:
                out.print(
                    f"{INDENT}{failure.source} ({failure.error_kind.value}): "
                    f"{_printable(failure.message)}",
                    markup=False,
                )

        if summary.keywords_by_source:
            out.print()
            out.print("[bold]📝 What each keyword found[/bold]: offers kept / found, per source")
            out.print(_keywords_table(summary))
            out.print(f"{INDENT}An offer found by several keywords counts for each of them.")

        order = [*STEP_NAMES, *sorted(summary.cost_by_step)]  # a step not named goes last
        steps = ", ".join(
            f"{STEP_NAMES.get(step, step)} ${summary.cost_by_step[step]:.4f}"
            for step in dict.fromkeys(order)
            if step in summary.cost_by_step
        )
        out.print()
        cost = f"[bold]💰 Cost: ${summary.total_cost_usd:.4f}[/bold]"
        out.print(cost + (f"  ({steps})" if steps else ""))


register_sink(ConsoleSink.name, lambda _settings: ConsoleSink())
