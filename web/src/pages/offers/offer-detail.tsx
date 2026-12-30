/**
 * One offer in full: facts, the tracking status, the text and its sources, then (folded, secondary)
 * the score per criterion, the draft of an application (written by the AI on request), and the note. Dismissing an offer first asks why, in one click (or
 * none), with the note at hand to add a detail. An archived offer says so under its status, and an
 * offer the user applied to is archived from here, or put back with the applications. The note
 * saves with its button, like every free text. The offer's text comes from third parties: its
 * Markdown is shown without raw HTML or links (`OfferText`), and only its sources' `https`
 * addresses are links, with where to apply when the site links another address for it.
 *
 * On a phone the banner is shorter, the title beside a smaller score, the sources' logos and the
 * status on the line under it; the status changes from a triage bar fixed at the bottom of the
 * screen, and the reasons to dismiss open in a sheet over the offer.
 */
import { Archive, ArchiveRestore, ArrowLeft, ArrowUpRight, Building2, CalendarDays, ChevronDown, CircleHelp, CircleX, Clock, Coins, Globe, Hourglass, Laptop, MapPin, Pencil, Sunrise } from "lucide-react";
import { useEffect, useRef, useState } from "react";

import type { Schemas } from "@/api/client";
import { ApplicationDraft } from "@/pages/offers/application-draft";
import { Fact } from "@/pages/offers/fact";
import { Field, fieldClasses, type FieldSave } from "@/components/form";
import { SourceLogo } from "@/components/source-logo";
import { OfferText } from "@/pages/offers/offer-text";
import { ScoreBadge } from "@/pages/offers/score-badge";
import { TrackingStatusBar, TrackingStatusControl, TrackingStatusIcon } from "@/pages/offers/tracking-status-control";
import { Button } from "@/components/ui/button";
import { Sheet, SheetContent, SheetTitle } from "@/components/ui/sheet";
import { useIsMobile } from "@/hooks/use-mobile";
import { messages } from "@/messages";
import { useDemoLinkHandlers } from "@/lib/demo-unavailable";
import { formatCriterion, formatDay, formatDuration, formatEffort, formatPay, formatTimeZone, formatUnconfirmed, formatWorkMode, formatWorkload } from "@/lib/format";
import { safeHref, siteLinks, siteName } from "@/lib/offer-links";
import { useOffer, useSaveArchived, useSaveNote, useSaveTracking, useUser } from "@/lib/queries";
import { DISMISSAL_REASONS, type DismissalReason, type TrackingStatus } from "@/lib/tracking-status";
import { cn } from "@/lib/utils";

export function OfferDetail({
  offerId,
  focusTitle = false,
  onBack,
  onDecided,
  onArchived = () => {},
}: {
  offerId: string;
  /** Opened in place of the list (below a laptop's width): the offer's title takes the focus once shown. */
  focusTitle?: boolean;
  onBack: () => void;
  onDecided: (status: TrackingStatus) => void;
  /** The offer the user applied to was archived, or put back with the applications. */
  onArchived?: () => void;
}) {
  const text = messages.offers;
  const labels = messages.facts.labels;
  const detail = useOffer(offerId);
  const phone = useIsMobile();
  const saveTracking = useSaveTracking();
  const saveArchived = useSaveArchived();
  const demoLink = useDemoLinkHandlers();
  const demo = useUser().data?.demo ?? false;
  // The note saves apart, so its failure shows under it only, not as a decision's; the two share
  // one queue (the mutation's scope), so a note then a status still arrive in that order, and a note
  // saved while a decision is on its way keeps that decision's status.
  const saveNote = useSaveNote();
  // The note as typed, not yet saved: a status or a reason chosen after typing sends it with the
  // decision, instead of writing the saved note back over it.
  const [noteDraft, setNoteDraft] = useState<{ offerId: string; note: string } | null>(null);
  // The offer whose reasons to dismiss are shown: the dismissal waits for one, or for "No reason".
  // `changing` when they were opened to change a dismissed offer's reason, kept for the sheet's
  // title while it closes, as the saved status changes under it.
  const [choosingReasonFor, setChoosingReasonFor] = useState<{ offerId: string; changing: boolean } | null>(null);
  const title = useRef<HTMLHeadingElement>(null);
  const shown = detail.data !== undefined;
  useEffect(() => {
    if (focusTitle && shown) title.current?.focus();
  }, [focusTitle, shown, offerId]);

  // A failed refresh keeps the offer on screen.
  if (!detail.data) {
    if (detail.isError) return <p className="rounded-4xl bg-card p-8 text-muted-foreground">{text.loadFailed}</p>;
    return <div className="min-h-64 rounded-4xl bg-card" aria-busy />;
  }

  const { offer, summary, tracking, trace_url: traceUrl } = detail.data;
  const facts: Partial<Schemas["SourceFacts"]> = offer.candidate.facts ?? {};
  const extracted = offer.extracted;
  // The facts as the inbox lists them, merged by the API (extracted, else the source's).
  const pay = formatPay(summary);
  const workMode = formatWorkMode(summary.remote_policy, summary.remote_regions);
  const location = summary.location;
  const client = summary.client;
  const language = extracted?.language ?? facts.language;
  const unconfirmed = formatUnconfirmed(summary.unconfirmed_requirements);
  const timeZone = formatTimeZone(extracted?.time_zone);
  const duration = formatDuration(summary);
  const workload = formatWorkload(summary.workload);
  const effort = formatEffort(offer.effort, summary.budget_max, summary.budget_currency);
  const links = siteLinks(offer.sources, offer.urls_by_source ?? {});
  // Where the user applies: the address the site links for it (an employer's careers site), else
  // the offer's own page on its first site.
  const applyHref = safeHref(facts.apply_url ?? undefined);
  const apply = applyHref ? { href: applyHref, host: siteName(applyHref) } : (links[0] ?? null);

  const choosingReason = choosingReasonFor?.offerId === offerId;
  // The detail stays mounted from one offer to the next: a failure is this offer's only.
  const saveFailed =
    (saveTracking.isError && saveTracking.variables.offerId === offerId) || (saveArchived.isError && saveArchived.variables.offerId === offerId);
  // An application is archived by hand (its tracking says when); any other offer on its own.
  const archived = tracking.status === "applied" ? tracking.archived_at != null : summary.archived === true;
  const toggleArchived = () => saveArchived.mutate({ offerId, archived: !archived }, { onSuccess: onArchived });
  const draft = noteDraft?.offerId === offerId ? noteDraft.note : null;
  const keepNote = (note: string) => setNoteDraft({ offerId, note });
  const save = (status: TrackingStatus, reason: DismissalReason | null = null) => {
    const note = draft !== null ? draft || null : (tracking.note ?? null);
    saveTracking.mutate({ offerId, status, reason, note }, { onSuccess: () => onDecided(status) });
  };
  const decide = (status: TrackingStatus) => {
    if (status === "dismissed") return setChoosingReasonFor({ offerId, changing: false });
    setChoosingReasonFor(null);
    save(status);
  };
  const dismiss = (reason: DismissalReason | null) => {
    setChoosingReasonFor(null);
    save("dismissed", reason);
  };
  const reasons = (
    <DismissalReasons initialNote={draft ?? tracking.note ?? ""} onNoteChange={keepNote} chosen={tracking.reason} onDismiss={dismiss} />
  );

  return (
    <article className="flex flex-col overflow-hidden rounded-4xl bg-card">
      <div className="flex flex-col gap-5 bg-brand-soft p-5 md:p-8">
        <Button variant="outline" className="self-start lg:hidden" onClick={onBack}>
          <ArrowLeft aria-hidden />
          {text.back}
        </Button>
        {/* The sources' logos on the right of the title, so the statuses below have the banner's
            whole width and stay on one line on a laptop. */}
        <div className="flex flex-col gap-5">
          <div className="flex items-center gap-4">
            {/* On a phone the title has the banner's width beside a smaller score, the logos and the status under it. */}
            <div className="flex min-w-0 flex-1 items-start gap-3.5 md:items-center md:gap-4">
              {offer.score && <ScoreBadge score={offer.score.score} size="lg" className="max-md:size-11 max-md:text-base" />}
              <div className="flex min-w-0 flex-col gap-1.5 md:gap-0.5">
                <h2
                  ref={title}
                  tabIndex={-1}
                  className="text-lg leading-snug font-bold tracking-[-0.01em] outline-none md:text-[22px] md:leading-tight md:tracking-[-0.02em]"
                >
                  {offer.title}
                </h2>
                <p className="font-medium text-muted-foreground max-md:text-sm">
                  {[client, text.published(formatDay(offer.published_at))].filter(Boolean).join(", ")}
                </p>
                {phone && (
                  <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-sm font-medium text-muted-foreground">
                    <span className="flex items-center gap-1.5">
                      <OfferSourceLogos sources={offer.sources} urls={offer.urls_by_source} size="sm" />
                    </span>
                    <span className="inline-flex items-center gap-1.5">
                      <TrackingStatusIcon status={tracking.status} className="size-4" />
                      <span className="sr-only">
                        {messages.trackingStatus.label}
                        {": "}
                      </span>
                      {messages.trackingStatus[tracking.status]}
                    </span>
                  </div>
                )}
              </div>
            </div>
            {!phone && (
              <div className="flex shrink-0 flex-col gap-2">
                <OfferSourceLogos sources={offer.sources} urls={offer.urls_by_source} size="md" />
              </div>
            )}
          </div>
          {!phone && <TrackingStatusControl value={tracking.status} onChange={decide} className="self-start" />}
          {choosingReason && !phone ? (
            <div role="group" aria-labelledby="dismiss-why" className="flex flex-col gap-2.5">
              <p id="dismiss-why" className="font-semibold">
                {text.dismissWhy}
              </p>
              {reasons}
            </div>
          ) : phone && tracking.status === "dismissed" ? (
            // The bar gives Dismissed's place to To review: the reason changes from here, in the same sheet.
            <Button variant="outline" className="h-10 self-start px-4 text-sm" onClick={() => setChoosingReasonFor({ offerId, changing: true })}>
              <CircleX aria-hidden />
              {tracking.reason ? (
                <>
                  <span className="sr-only">
                    {labels.dismissalReason}
                    {": "}
                  </span>{" "}
                  {messages.dismissalReason[tracking.reason]}
                  <span className="sr-only">{text.changeReason}</span>
                </>
              ) : (
                text.addReason
              )}
              <Pencil aria-hidden />
            </Button>
          ) : (
            tracking.reason && (
              <Fact icon={CircleX} label={labels.dismissalReason}>
                {messages.dismissalReason[tracking.reason]}
              </Fact>
            )
          )}
          {(archived || tracking.status === "applied") && (
            <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
              {archived && (
                <span className="inline-flex items-center gap-1.5 font-medium text-muted-foreground">
                  <Archive aria-hidden className="size-4" />
                  {text.archived}
                </span>
              )}
              {tracking.status === "applied" && (
                <Button variant="outline" className="h-10 px-4 text-sm" disabled={saveArchived.isPending} onClick={toggleArchived}>
                  {archived ? <ArchiveRestore aria-hidden /> : <Archive aria-hidden />}
                  {archived ? text.unarchive : text.archive}
                </Button>
              )}
            </div>
          )}
          {/* On a phone the triage bar says it. */}
          {saveFailed && !phone && (
            <p role="alert" className="text-sm text-destructive">
              {text.saveFailed}
            </p>
          )}
        </div>
      </div>

      {/* On a phone the bottom stays clear of the triage bar. */}
      <div className="flex flex-col gap-6 p-5 pb-28 md:p-8">
        <div className="grid grid-cols-[repeat(auto-fill,minmax(170px,1fr))] gap-x-5 gap-y-3">
          <Fact icon={Coins} label={pay.label}>{pay.text ?? text.unknown}</Fact>
          {offer.effort && <Fact icon={Hourglass} label={labels.effort}>{effort ?? messages.facts.effortNotCounted}</Fact>}
          <Fact icon={Laptop} label={labels.workMode}>{workMode ?? text.unknown}</Fact>
          {location && <Fact icon={MapPin} label={labels.location}>{location}</Fact>}
          {timeZone && <Fact icon={Sunrise} label={labels.timeZone}>{timeZone}</Fact>}
          <Fact icon={Clock} label={labels.duration}>{duration ?? text.unknown}</Fact>
          <Fact icon={CalendarDays} label={labels.workload}>{workload ?? text.unknown}</Fact>
          {client && <Fact icon={Building2} label={labels.client}>{client}</Fact>}
          {language && <Fact icon={Globe} label={labels.language}>{language.toUpperCase()}</Fact>}
          {unconfirmed && <Fact icon={CircleHelp} label={labels.unconfirmed} tone="warning">{unconfirmed}</Fact>}
        </div>

        {/* What the estimate counted, or why it could not, in the model's words, so it can be checked. */}
        {offer.effort?.counted && <p className="text-[13px] text-muted-foreground">{offer.effort.counted}</p>}

        <OfferText>{offer.candidate.text}</OfferText>

        <div className="flex flex-wrap gap-2">
          {applyHref && apply && (
            <a
              href={apply.href}
              target="_blank"
              rel="noopener noreferrer"
              {...demoLink}
              className="inline-flex h-10 items-center gap-1.5 rounded-full border-[1.5px] border-muted px-4 text-sm font-semibold text-brand hover:bg-brand-soft"
            >
              {text.applyOn(apply.host)}
              <ArrowUpRight aria-hidden className="size-4" />
            </a>
          )}
          {links.map((link) => (
            <a
              key={link.href}
              href={link.href}
              target="_blank"
              rel="noopener noreferrer"
              {...demoLink}
              className="inline-flex h-10 items-center gap-1.5 rounded-full border-[1.5px] border-muted px-4 text-sm font-semibold text-brand hover:bg-brand-soft"
            >
              {text.openOn(link.host)}
              <ArrowUpRight aria-hidden className="size-4" />
            </a>
          ))}
          {/* Sent when the deployment names its LangSmith project: what the AI did for this offer. */}
          {traceUrl && (
            <a
              href={traceUrl}
              target="_blank"
              rel="noopener noreferrer"
              title={text.openTraceHint}
              className="inline-flex h-10 items-center gap-1.5 rounded-full border-[1.5px] border-muted px-4 text-sm font-semibold text-muted-foreground hover:bg-muted"
            >
              {text.openTrace}
              <ArrowUpRight aria-hidden className="size-4" />
            </a>
          )}
        </div>

        {/* Open on a demo, where a visitor came to see how an offer is scored; keyed by the offer, so
            each one opens as it should rather than as the last one was left. */}
        <details key={`score-${offerId}`} open={demo || undefined} className="group border-t border-muted pt-2">
          <summary className="inline-flex h-11 cursor-pointer list-none items-center gap-2 font-semibold text-brand [&::-webkit-details-marker]:hidden">
            {text.scoreDetail}
            <ChevronDown aria-hidden className="size-4 transition-transform group-open:rotate-180" />
          </summary>
          <div className="flex flex-col gap-3 pt-2">
            {offer.score?.criteria.map((criterion) => (
              <div key={criterion.criterion_id} className="grid grid-cols-[2rem_1fr] items-baseline gap-3">
                <span className="font-bold text-brand tabular-nums">{criterion.rating ?? "–"}</span>
                <p>
                  <span className="font-semibold">{formatCriterion(criterion.criterion_id)}.</span>{" "}
                  <span className="text-muted-foreground">{criterion.explanation}</span>
                </p>
              </div>
            ))}
            {offer.relevance && (
              <p className="text-muted-foreground">
                <span className="font-semibold text-foreground">{text.relevance} {offer.relevance.rating}/10.</span>{" "}
                {offer.relevance.reason}
              </p>
            )}
          </div>
        </details>

        <ApplicationDraft
          key={`draft-${offerId}`}
          offerId={offerId}
          offerTitle={offer.title}
          draft={detail.data.application_draft ?? null}
          cv={detail.data.tailored_cv ?? null}
          questions={facts.application_questions?.length ?? 0}
          apply={apply}
          applied={tracking.status === "applied"}
          onApplied={() => save("applied")}
          marking={saveTracking.isPending}
          markFailed={saveFailed}
        />

        {/* While a reason is asked, the note is next to the reasons. */}
        {!choosingReason && (
          <NoteField
            key={offerId}
            initial={tracking.note ?? ""}
            draft={draft}
            onChange={keepNote}
            onSave={(note) => saveNote.mutateAsync({ offerId, note: note || null })}
          />
        )}
      </div>
      {phone && <TrackingStatusBar value={tracking.status} onChange={decide} failure={saveFailed ? text.saveFailed : null} />}
      <Sheet open={phone && choosingReason} onOpenChange={(open) => !open && setChoosingReasonFor(null)}>
        <SheetContent
          side="bottom"
          aria-describedby={undefined}
          // The sheet itself takes the focus, not the note: a phone's keyboard would hide the reasons.
          onOpenAutoFocus={(event) => {
            event.preventDefault();
            (event.currentTarget as HTMLElement).focus();
          }}
          className="max-h-[85svh] gap-3.5 overflow-y-auto rounded-t-[32px] border-0 bg-card p-5 pb-[max(1.5rem,env(safe-area-inset-bottom))] text-base text-foreground"
        >
          <SheetTitle className="pr-10 text-lg font-bold">{choosingReasonFor?.changing ? text.dismissedWhy : text.dismissWhy}</SheetTitle>
          {reasons}
        </SheetContent>
      </Sheet>
    </article>
  );
}

/**
 * The offer's sources' logos, each a link to the offer where that source lists it, named after the
 * site it opens: an aggregator's copy opens the site it took the offer from. A logo shows as it is,
 * with no fill under it, like every logo; it dims on hover and rings on focus.
 */
function OfferSourceLogos({ sources, urls, size }: { sources: string[]; urls?: Record<string, string> | null; size: "sm" | "md" }) {
  const text = messages.offers;
  const demoLink = useDemoLinkHandlers();
  return [...new Set(sources)].map((source) => {
    const href = safeHref(urls?.[source]);
    if (!href) return <SourceLogo key={source} source={source} size={size} />;
    const label = text.openOn(siteName(href));
    return (
      <a
        key={source}
        href={href}
        target="_blank"
        rel="noopener noreferrer"
        aria-label={label}
        title={label}
        {...demoLink}
        className="flex rounded-xl transition-opacity hover:opacity-75 focus-visible:ring-3 focus-visible:ring-ring/50 focus-visible:outline-none"
      >
        <SourceLogo source={source} size={size} decorative />
      </a>
    );
  });
}

/** The note and the reasons to dismiss: a reason, or "No reason", dismisses the offer with the note. */
function DismissalReasons({
  initialNote,
  onNoteChange,
  chosen,
  onDismiss,
}: {
  initialNote: string;
  onNoteChange: (note: string) => void;
  chosen: DismissalReason | null | undefined;
  onDismiss: (reason: DismissalReason | null) => void;
}) {
  return (
    <>
      <DismissalNote initial={initialNote} onChange={onNoteChange} />
      <div className="flex flex-wrap gap-2">
        {DISMISSAL_REASONS.map((reason) => (
          <Button key={reason} variant={reason === chosen ? "default" : "outline"} aria-pressed={reason === chosen} onClick={() => onDismiss(reason)}>
            {messages.dismissalReason[reason]}
          </Button>
        ))}
        <Button variant="secondary" onClick={() => onDismiss(null)}>
          {messages.offers.dismissWithoutReason}
        </Button>
      </div>
    </>
  );
}

/** The note, next to the reasons to dismiss: sent with the reason chosen. */
function DismissalNote({ initial, onChange }: { initial: string; onChange: (note: string) => void }) {
  const text = messages.offers;
  const [note, setNote] = useState(initial);
  return (
    <textarea
      aria-label={text.note}
      rows={2}
      maxLength={2000}
      value={note}
      placeholder={text.dismissNotePlaceholder}
      onChange={(event) => {
        setNote(event.target.value);
        onChange(event.target.value);
      }}
      className={cn(fieldClasses, "resize-y bg-card py-3")}
    />
  );
}

/** The note on the offer, saved with its button once changed, then a discreet "Saved". */
function NoteField({
  initial,
  draft,
  onChange,
  onSave,
}: {
  initial: string;
  /** What the user typed and has not saved yet, kept while the reasons were asked. */
  draft: string | null;
  onChange: (note: string) => void;
  onSave: (note: string) => Promise<unknown>;
}) {
  const [note, setNote] = useState(draft ?? initial);
  const [saving, setSaving] = useState(false);
  const [saved, setSaved] = useState(false);
  const [failure, setFailure] = useState<string | null>(null);
  const change = (value: string) => {
    setNote(value);
    setSaved(false);
    onChange(value);
  };
  const save: FieldSave = {
    saving,
    saved,
    failure,
    unsaved: note !== initial,
    onSave: () => {
      setSaving(true);
      setFailure(null);
      onSave(note)
        .then(() => setSaved(true))
        .catch(() => setFailure(messages.form.saveFailed))
        .finally(() => setSaving(false));
    },
    onCancel: () => change(initial),
  };
  return (
    <Field id="offer-note" label={messages.offers.note} save={save}>
      <textarea
        id="offer-note"
        rows={2}
        maxLength={2000}
        value={note}
        placeholder={messages.offers.notePlaceholder}
        onChange={(event) => change(event.target.value)}
        className={cn(fieldClasses, "resize-y py-3")}
      />
    </Field>
  );
}
