"""The summary of the user's recent triage, read by the score as a hint.

At the start of a run, the offers the user lately kept or dismissed (`TriageDecision`) are summed
up by an LLM into a few patterns: what the kept offers share, what the dismissed ones share, with
how many of each. The score reads it beside the profile, secondary to the criteria. Only the full
offer is judged against it: the relevance filter, which often reads a title alone, never sees it.

Before the model reads them, code sets aside what would mislead it:

- the same offer listed several times (same title and client; an offer with no client is never
  taken for another): kept once when every copy got the same decision, set aside altogether when
  the copies were decided differently, whatever the reasons;
- a dismissal whose reason a filter decides on (pay, work mode, contract) or that says nothing
  of the offer (no longer available): it tells of a filter that missed, not of a preference.

After, the summary keeps three groups, each pattern one or two sentences with its counts: what
the kept offers share, what the dismissed ones share (each resting on two offers at least and
not outweighed by the opposite decisions), and the themes found in both with nothing telling
them apart, which draw no rule. Counts larger than the decisions read are made up and dropped.
Five patterns at most per group (three mixed), each cut to `MAX_PATTERN_CHARS` at a sentence's
end, so the summary stays a short read whatever the model writes.
"""

import hashlib
import json
import re
from collections import defaultdict
from typing import Any

from pydantic import BaseModel, Field

from indijobhunter.analysis.prompting import as_yaml, build_messages, profile_block, prompt_source
from indijobhunter.config.profile import Profile
from indijobhunter.config.settings import StepModelConfig
from indijobhunter.dedup import normalize_text
from indijobhunter.domain.results import StepCost
from indijobhunter.domain.triage import DismissalReason, TriageDecision
from indijobhunter.llm.client import LLMClient

STEP = "triage_summary"

# Fewer decisions than this tell nothing yet: no summary.
MIN_DECISIONS = 5
# A pattern rests on this many offers at least.
MIN_SUPPORT = 2
MAX_PER_GROUP = 5
MAX_MIXED = 3
MAX_PATTERN_CHARS = 400
MIXED_TITLE = "Mixed, no rule drawn:"
# A note as the model reads it: enough for what the user meant, bounded for the cost.
MAX_NOTE_CHARS = 300
# Dismissal reasons that say nothing of the work the user wants: a filter decides on them, or the
# offer was simply gone.
REASONS_LEFT_OUT: frozenset[DismissalReason] = frozenset(
    {"rate", "work_mode", "contract", "unavailable"}
)
# Each decision's stack, as the model reads it.
MAX_STACK_ITEMS = 8
# The score's justification, as the model reads it: enough to say what the score saw.
MAX_SCORE_REASON_CHARS = 200

POSITIVE = frozenset({"interested", "applied"})


class TriagePattern(BaseModel):
    # The pattern comes before its counts: a model writes the fields in order.
    pattern: str = Field(
        description='One or two sentences in English, addressing the person as "you": what these '
        "offers share, with concrete examples (a field, a piece of software, a kind of client); "
        "in `kept` and `dismissed`, for a theme on both sides, what tells them apart, and what the "
        "score got wrong when these offers show it; in `mixed`, one short sentence saying that "
        "nothing does."
    )
    kept: int = Field(ge=0, description="How many kept offers show it.")
    dismissed: int = Field(ge=0, description="How many dismissed offers show it.")


class TriageSummaryOutput(BaseModel):
    """The patterns of the person's recent triage: what they kept, what they dismissed, and the
    themes found on both sides."""

    # A model may leave out a group it has nothing for: an empty one, not a failed call.
    kept: list[TriagePattern] = Field(
        default_factory=list,
        description="What the kept offers have in common, the best supported first; up to 5.",
    )
    dismissed: list[TriagePattern] = Field(
        default_factory=list,
        description="What the dismissed offers have in common, the best supported first; up to 5.",
    )
    mixed: list[TriagePattern] = Field(
        default_factory=list,
        description="Themes found in both kept and dismissed offers with nothing in them telling "
        "which way the person goes; up to 3, often none.",
    )


def _offer_key(decision: TriageDecision) -> tuple[str, str]:
    """Copies of one offer share a title and a client; without a client, as the run's own
    deduplication, an offer is only itself."""
    client = normalize_text(decision.client)
    if client is None:
        return "offer", decision.offer_id
    return normalize_text(decision.title) or "", client


def decisions_to_summarize(decisions: list[TriageDecision]) -> list[TriageDecision]:
    """The decisions the model reads, newest first: each offer once, no offer whose copies were
    decided differently, and none of the dismissals a filter decides on."""
    by_offer: defaultdict[tuple[str, str], list[TriageDecision]] = defaultdict(list)
    for decision in sorted(decisions, key=lambda d: (d.decided_at, d.offer_id), reverse=True):
        by_offer[_offer_key(decision)].append(decision)
    consistent = [
        copies[0]
        for copies in by_offer.values()
        if len({copy.decision in POSITIVE for copy in copies}) == 1
    ]
    return [
        d for d in consistent if not (d.decision == "dismissed" and d.reason in REASONS_LEFT_OUT)
    ]


def _decision_for_prompt(decision: TriageDecision) -> dict[str, Any]:
    entry: dict[str, Any] = {"decision": decision.decision}
    if decision.reason:
        entry["reason"] = decision.reason
    if decision.note:
        entry["note"] = decision.note[:MAX_NOTE_CHARS]
    entry["title"] = decision.title
    if decision.client:
        entry["client"] = decision.client
    if decision.stack:
        entry["stack"] = decision.stack[:MAX_STACK_ITEMS]
    entry["score"] = decision.score
    if decision.score_reason:
        entry["score_reason"] = _cut(decision.score_reason, MAX_SCORE_REASON_CHARS)
    return entry


def triage_fingerprint(
    decisions: list[TriageDecision], profile: Profile, model: StepModelConfig
) -> str:
    """What the summary depends on: the decisions it reads, the profile, the prompt and the step's
    model, a choice of the Settings page. The same fingerprint gives the same summary, so a run
    reuses the last one instead of paying again; a new model writes a new one."""
    payload = {
        "decisions": [d.model_dump(mode="json") for d in decisions],
        "profile": profile_block(profile),
        "prompt": prompt_source("triage_summary"),
        "model": model.model_dump(mode="json"),
    }
    return hashlib.sha256(json.dumps(payload, sort_keys=True).encode("utf-8")).hexdigest()


# A sentence's end: its stop, then a space and a capital letter, so "e.g. a tool" is not one.
_SENTENCE_END = re.compile(r"[.!?](?= [A-Z])")


def _cut(text: str, limit: int = MAX_PATTERN_CHARS) -> str:
    """`text` on one line, cut at the last sentence's end within `limit` characters (or at a
    word's, with an ellipsis, when no sentence ends there)."""
    text = " ".join(text.split())
    if len(text) <= limit:
        return text
    ends = [m.end() for m in _SENTENCE_END.finditer(text[: limit + 1])]
    if ends and ends[-1] <= limit:
        return text[: ends[-1]]
    return text[:limit].rsplit(" ", 1)[0] + "…"


def _counts_hold(pattern: TriagePattern, kept_total: int, dismissed_total: int) -> bool:
    # A count larger than the decisions read is made up.
    return (
        pattern.kept <= kept_total
        and pattern.dismissed <= dismissed_total
        and bool(pattern.pattern.strip())
    )


def _group(
    patterns: list[TriagePattern], supporting: str, kept_total: int, dismissed_total: int
) -> list[TriagePattern]:
    """The patterns of the kept or dismissed group that two offers support and the opposite
    decisions do not outweigh, the most ahead first."""
    opposite = "dismissed" if supporting == "kept" else "kept"

    def lead(pattern: TriagePattern) -> int:
        counts = {"kept": pattern.kept, "dismissed": pattern.dismissed}
        return counts[supporting] - counts[opposite]

    held = [
        p
        for p in patterns
        if _counts_hold(p, kept_total, dismissed_total)
        and getattr(p, supporting) >= MIN_SUPPORT
        and lead(p) > 0
    ]
    return sorted(held, key=lead, reverse=True)[:MAX_PER_GROUP]


def render_summary(output: TriageSummaryOutput, kept_total: int, dismissed_total: int) -> str:
    """The summary the score reads: what was kept, what was dismissed, what is mixed, each pattern
    on its line with its counts; empty when no pattern holds. `kept_total` and `dismissed_total`
    are the decisions the model read."""
    mixed = [
        p
        for p in output.mixed
        if _counts_hold(p, kept_total, dismissed_total) and p.kept >= 1 and p.dismissed >= 1
    ][:MAX_MIXED]
    groups = [
        (
            f"What you kept ({kept_total} offers):",
            _group(output.kept, "kept", kept_total, dismissed_total),
        ),
        (
            f"What you dismissed ({dismissed_total} offers):",
            _group(output.dismissed, "dismissed", kept_total, dismissed_total),
        ),
        (MIXED_TITLE, mixed),
    ]
    lines: list[str] = []
    for title, patterns in groups:
        if patterns:
            lines.append(title)
            lines += [
                f"- {_cut(p.pattern)} ({p.kept} kept, {p.dismissed} dismissed)" for p in patterns
            ]
    return "\n".join(lines)


def count_patterns(summary: str) -> int:
    """How many preferences a rendered summary holds: the patterns of its kept and dismissed
    groups, not their titles nor the mixed themes, which draw no rule."""
    count, in_mixed = 0, False
    for line in summary.splitlines():
        if not line.startswith("- "):
            in_mixed = line == MIXED_TITLE
        elif not in_mixed:
            count += 1
    return count


def summarize_triage(
    decisions: list[TriageDecision],
    profile: Profile,
    llm: LLMClient,
    metadata: dict[str, Any],
) -> tuple[str, StepCost]:
    """Have the LLM sum up `decisions` (as `decisions_to_summarize` returns them) against the
    profile, and return the patterns the score reads."""
    kept = sum(1 for d in decisions if d.decision in POSITIVE)
    messages = build_messages(
        "triage_summary",
        profile=profile_block(profile),
        counts=f"{kept} kept, {len(decisions) - kept} dismissed",
        decisions=as_yaml({"decisions": [_decision_for_prompt(d) for d in decisions]}),
    )
    result = llm.invoke_structured(STEP, TriageSummaryOutput, messages, metadata)
    return render_summary(result.parsed, kept, len(decisions) - kept), result.cost
