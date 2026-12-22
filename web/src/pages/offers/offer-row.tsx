/**
 * One offer in the list: score, title, whether it is new, and what decides at a glance; in the
 * archive, which holds every status, its status too.
 */
import { CalendarDays, CircleHelp, Clock, Coins, Laptop, MapPin } from "lucide-react";

import type { Schemas } from "@/api/client";
import { Fact } from "@/pages/offers/fact";
import { ScoreBadge } from "@/pages/offers/score-badge";
import { messages } from "@/messages";
import { formatDuration, formatPay, formatUnconfirmed, formatWorkMode, formatWorkload } from "@/lib/format";
import { TRACKING_STATUS_ICONS } from "@/lib/tracking-status";
import { cn } from "@/lib/utils";

export function OfferRow({
  offer,
  selected,
  stale = false,
  onSelect,
}: {
  offer: Schemas["InboxOffer"];
  selected: boolean;
  stale?: boolean;
  onSelect: () => void;
}) {
  const labels = messages.facts.labels;
  const pay = formatPay(offer);
  const workMode = formatWorkMode(offer.remote_policy, offer.remote_regions);
  const unconfirmed = formatUnconfirmed(offer.unconfirmed_requirements);
  const duration = formatDuration(offer);
  const workload = formatWorkload(offer.workload);
  return (
    <button
      type="button"
      data-offer-id={offer.offer_id}
      onClick={onSelect}
      disabled={stale}
      aria-current={selected ? "true" : undefined}
      className={cn(
        "flex w-full items-center gap-4 rounded-3xl p-3 pr-4 text-left transition-colors outline-none focus-visible:ring-3 focus-visible:ring-ring/50",
        selected ? "bg-card" : "hover:bg-accent",
        stale && "opacity-50",
      )}
    >
      <ScoreBadge score={offer.score} />
      <span className="flex min-w-0 flex-col gap-1">
        {offer.is_new && (
          // Information, not a control: a dot and a word in the accent, with no fill, on a line of
          // its own so the title keeps its first line.
          <span title={messages.offers.newOfferHint} className="inline-flex items-center gap-1.5 text-xs font-semibold text-brand">
            <span aria-hidden className="size-2 rounded-full bg-brand" />
            {messages.offers.newOffer}
          </span>
        )}
        {/* A space for screen readers, between the mark and the title; a flex column draws none. */}
        {offer.is_new && " "}
        <span className="leading-snug font-semibold">{offer.title}</span>
        <span className="flex flex-wrap gap-x-3.5 gap-y-0.5">
          {offer.archived && (
            <Fact icon={TRACKING_STATUS_ICONS[offer.tracking]} label={messages.trackingStatus.label} size="sm">
              {messages.trackingStatus[offer.tracking]}
            </Fact>
          )}
          {pay.text && <Fact icon={Coins} label={pay.label} size="sm">{pay.text}</Fact>}
          {workMode && <Fact icon={Laptop} label={labels.workMode} size="sm">{workMode}</Fact>}
          {offer.location && <Fact icon={MapPin} label={labels.location} size="sm">{offer.location}</Fact>}
          {duration && <Fact icon={Clock} label={labels.duration} size="sm">{duration}</Fact>}
          {workload && <Fact icon={CalendarDays} label={labels.workload} size="sm">{workload}</Fact>}
          {unconfirmed && <Fact icon={CircleHelp} label={labels.unconfirmed} size="sm" tone="warning">{unconfirmed}</Fact>}
        </span>
      </span>
    </button>
  );
}
