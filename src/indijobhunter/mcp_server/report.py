"""The report of a search, in Markdown, laid out by code: the same sections in the same order every
day, so the conversation shows it as it is and two days compare at a glance.

Its parts: the search (when, the window, the keywords), each site's count, the funnel step by
step, then the offers kept, best first, each as the same card, in pages. Every text that comes
from an offer (a title, a client, the AI's reading of it) is a third party's: it is put on one
line, cut, and its Markdown escaped, so it can neither break the layout nor pass for the report's
own words.
"""

import re
from collections import Counter
from datetime import datetime

from indijobhunter.domain.output import (
    FilterStage,
    OfferStatus,
    QualifiedOffer,
    RunResult,
    RunSummary,
)
from indijobhunter.sinks.console import STAGE_REASONS, WORK_MODE_NAMES, WORK_MODE_REASONS
from indijobhunter.sources import SOURCE_REGISTRY

OFFERS_PER_PAGE = 10
_TITLE_CHARS = 140
_LINE_CHARS = 300
_MARKDOWN_SPECIALS = re.compile(r"([\\`*_{}\[\]()<>#+!|~])")
_CRITERION_NAMES = {
    "work_fit": "Work",
    "skills_fit": "Skills",
    "role_fit": "Role",
    "clarity": "Clarity",
}
_DURATION_NAMES = {"short": "under 2 months", "intermediate": "2 to 6 months", "long": "6 months+"}
# The run's steps that set offers aside, in the funnel's order, as `RunSummary.stopped_by_step`
# names them.
_FUNNEL_STEPS = (
    ("pre_filter_offers", "Set aside by code before the AI"),
    ("rate_relevance", "Judged off-topic by the AI"),
    ("qualify_offer", "Set aside on the facts the AI read"),
)


def third_party_text(text: str | None, limit: int = _LINE_CHARS) -> str:
    """A third party's text on one line, cut at `limit`, its Markdown escaped."""
    if not text:
        return "-"
    line = " ".join(text.split())
    if len(line) > limit:
        line = line[: limit - 1].rstrip() + "…"
    return _MARKDOWN_SPECIALS.sub(r"\\\1", line)


def _site(name: str) -> str:
    spec = SOURCE_REGISTRY.get(name)
    return spec.display_name if spec and spec.display_name else name


def _day(moment: datetime) -> str:
    return f"{moment:%d %b %Y}"


def _moment(moment: datetime) -> str:
    return f"{moment:%d %b %Y %H:%M} UTC"


def _pay(offer: QualifiedOffer) -> str:
    facts = offer.extracted
    if facts is None:
        return "-"
    for low, high, currency, unit in (
        (facts.daily_rate_min, facts.daily_rate_max, facts.daily_rate_currency, "day"),
        (facts.hourly_rate_min, facts.hourly_rate_max, facts.hourly_rate_currency, "hour"),
        (facts.monthly_pay_min, facts.monthly_pay_max, facts.monthly_pay_currency, "month"),
        (facts.budget_min, facts.budget_max, facts.budget_currency, "project"),
    ):
        if low is None and high is None:
            continue
        if low is None or high is None or low == high:
            amount = f"{high if low is None else low:,.0f}"
        else:
            amount = f"{low:,.0f}–{high:,.0f}"
        unit_text = f"{third_party_text(currency, 8)}/{unit}" if currency else f"/{unit}"
        return f"{amount} {unit_text}".replace(" /", "/")
    return "not stated"


def _work_mode(offer: QualifiedOffer) -> str:
    if offer.extracted is None:
        return "-"
    return WORK_MODE_NAMES[offer.extracted.work_mode.remote_policy].replace("-", "not stated")


def _duration(offer: QualifiedOffer) -> str:
    facts = offer.extracted
    if facts is None:
        return "-"
    if facts.duration_text:
        return third_party_text(facts.duration_text, 60)
    if facts.duration is not None:
        return _DURATION_NAMES[facts.duration.value]
    return "not stated"


def _offer_card(rank: int, offer: QualifiedOffer) -> list[str]:
    """One offer kept, always the same lines in the same order."""
    score = offer.score.score if offer.score else 0
    facts = offer.extracted
    lines = [
        f"### {rank}. {third_party_text(offer.title, _TITLE_CHARS)} — {score}/100",
        "",
        f"- **Client:** {third_party_text(facts.client if facts else None, 80)}"
        f" · **Sites:** {', '.join(_site(s) for s in offer.sources)}",
        f"- **Pay:** {_pay(offer)} · **Work mode:** {_work_mode(offer)}"
        f" · **Duration:** {_duration(offer)}",
        f"- **Place:** {third_party_text(facts.location_text if facts else None, 80)}"
        f" · **Published:** {_day(offer.published_at)}",
    ]
    if offer.score is not None:
        lines.append(f"- **Why:** {third_party_text(offer.score.justification)}")
        ratings = " · ".join(
            f"{_CRITERION_NAMES.get(c.criterion_id, c.criterion_id)} "
            f"{'-' if c.rating is None else f'{c.rating:g}'}/10"
            for c in offer.score.criteria
        )
        lines.append(f"- **Criteria:** {ratings}")
    unconfirmed = [r.replace("_", " ") for r in offer.unconfirmed_requirements]
    if offer.work_mode is not None and "place" in offer.work_mode.missing:
        # A hybrid or onsite offer whose place is too vague to check the home area: kept, as
        # the inbox keeps it, but the user should know its distance is unchecked.
        unconfirmed.append("where it is, against your home area")
    if unconfirmed:
        lines.append(f"- **Not stated by the offer, to check:** {', '.join(unconfirmed)}")
    links = " · ".join(
        f"[{_site(source)}](<{url.replace('>', '%3E')}>)"
        for source, url in offer.urls_by_source.items()
    )
    lines.append(f"- **Links:** {links or '-'}")
    lines.append("")
    return lines


def _keywords(summary: RunSummary) -> list[str]:
    """What each keyword found and kept, all sites together: a keyword that finds nothing, or
    only offers set aside, is one to change."""
    if not summary.search_keywords:
        return []
    lines = ["## Keywords", "", "| Keyword | Offers found | Kept |", "|---|---:|---:|"]
    for keyword in summary.search_keywords:
        yields = [by[keyword] for by in summary.keywords_by_source.values() if keyword in by]
        found = sum(y.found for y in yields)
        kept = sum(y.qualified for y in yields)
        lines.append(f"| {third_party_text(keyword, 60)} | {found} | {kept} |")
    return [*lines, ""]


def _funnel(result: RunResult) -> list[str]:
    summary = result.summary
    collected = sum(summary.items_by_source.values())
    lines = ["## Funnel", "", "| Step | Offers |", "|---|---:|", f"| Collected | {collected} |"]
    if summary.merged_count:
        lines.append(f"| The same mission on several sites, merged | -{summary.merged_count} |")
    if summary.already_seen_count:
        lines.append(f"| Already judged on an earlier day | -{summary.already_seen_count} |")
    for step, label in _FUNNEL_STEPS:
        stopped = summary.stopped_by_step.get(step, {})
        if not stopped:
            continue
        lines.append(f"| {label} | -{sum(stopped.values())} |")
        for stage, count in sorted(stopped.items(), key=lambda item: -item[1]):
            reason = STAGE_REASONS.get(FilterStage(stage), stage) if stage in FilterStage else stage
            lines.append(f"| · {reason} | {count} |")
    errors = summary.offers_by_status.get(OfferStatus.ERROR.value, 0)
    if errors:
        unjudged = "Not judged (no answer in time); a search within a day reads it again"
        lines.append(f"| {unjudged} | -{errors} |")
    kept = summary.offers_by_status.get(OfferStatus.QUALIFIED.value, 0)
    lines.append(f"| **Kept** | **{kept}** |")
    lines.append("")
    return lines


def _work_mode_reasons(offers: list[QualifiedOffer]) -> list[str]:
    reasons = Counter(
        WORK_MODE_REASONS.get(reason, reason)
        for offer in offers
        if offer.work_mode is not None
        for reason in offer.work_mode.reasons
    )
    return [f"{count} {reason}" for reason, count in reasons.most_common()]


def render_report(result: RunResult, offset: int = 0, limit: int = OFFERS_PER_PAGE) -> str:
    """The search's report, its offers kept from `offset`, `limit` of them; the header and the
    funnel on the first page only, a line saying where the next page starts on every page."""
    summary = result.summary
    kept = sorted(
        (o for o in result.offers if o.status is OfferStatus.QUALIFIED),
        key=lambda o: o.score.score if o.score else 0,
        reverse=True,
    )
    lines: list[str] = []
    if offset == 0:
        lines += [
            f"# IndiJobHunter · search of {_day(summary.started_at)}",
            "",
            f"Offers published in the {summary.lookback_days * 24} hours before "
            f"{_moment(summary.started_at)}. Keywords: "
            f"{', '.join(third_party_text(k, 60) for k in summary.search_keywords) or '-'}.",
            "",
            "## Sites",
            "",
            "| Site | Offers read | Kept |",
            "|---|---:|---:|",
        ]
        for source in sorted({*summary.items_by_source, *summary.failed_sources}):
            if source in summary.failed_sources:
                failed = "failed; a search within a day reads it again"
                lines.append(f"| {_site(source)} | {failed} | - |")
            else:
                read = f"{summary.items_by_source.get(source, 0)}"
                if source in summary.truncated_sources:
                    read += " (stopped early)"
                lines.append(
                    f"| {_site(source)} | {read} | {summary.qualified_by_source.get(source, 0)} |"
                )
        lines.append("")
        if stopped := [_site(s) for s in summary.truncated_sources]:
            lines += [
                f"Stopped early: {', '.join(stopped)}. The site refused the next requests, or its "
                "page limit came first, so it did not read all of its offers; a search within a "
                "day reads it again.",
                "",
            ]
        lines += _keywords(summary)
        lines += _funnel(result)
        excluded = [o for o in result.offers if o.status is OfferStatus.EXCLUDED]
        if where := _work_mode_reasons(excluded):
            lines += [f"Work mode or place: {', '.join(where)}.", ""]
    page = kept[offset : offset + limit]
    if not kept:
        lines += ["## Offers kept", "", "No offer kept today.", ""]
    elif page:
        last = offset + len(page)
        lines += [f"## Offers kept, best first ({offset + 1}–{last} of {len(kept)})", ""]
        for rank, offer in enumerate(page, offset + 1):
            lines += _offer_card(rank, offer)
        if last < len(kept):
            lines.append(f"_More offers: call indijobhunter_get_report with offset={last}._")
    else:
        lines.append(f"_No offer from {offset + 1}: the search kept {len(kept)}._")
    return "\n".join(lines).rstrip() + "\n"
