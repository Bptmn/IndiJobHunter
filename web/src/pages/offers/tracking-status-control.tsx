import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";
import { useMessages } from "@/i18n";
import { TRACKING_STATUSES, TRACKING_STATUS_ICONS as statusIcons, type TrackingStatus } from "@/lib/tracking-status";

/** The icon of a tracking status, as the controls show it. */
export function TrackingStatusIcon({ status, className }: { status: TrackingStatus; className?: string }) {
  const Icon = statusIcons[status];
  return <Icon aria-hidden className={className} />;
}

/** The four tracking statuses as one segmented control, the chosen one filled: the wide screen's. */
export function TrackingStatusControl({
  value,
  onChange,
  className,
}: {
  value: TrackingStatus;
  onChange: (status: TrackingStatus) => void;
  className?: string;
}) {
  const messages = useMessages();
  return (
    <div
      role="group"
      aria-label={messages.trackingStatus.label}
      // A 26 px radius is a pill on one line and a rounded block when the buttons wrap.
      className={cn("inline-flex flex-wrap gap-1 rounded-[26px] bg-card p-1", className)}
    >
      {TRACKING_STATUSES.map((status) => {
        const Icon = statusIcons[status];
        const chosen = status === value;
        return (
          <button
            key={status}
            type="button"
            aria-pressed={chosen}
            onClick={() => onChange(status)}
            className={cn(
              "inline-flex h-11 items-center gap-2 rounded-full pr-[18px] pl-3.5 font-semibold transition-colors outline-none focus-visible:ring-3 focus-visible:ring-ring/50",
              chosen ? "bg-primary text-primary-foreground" : "hover:bg-accent",
            )}
          >
            <Icon aria-hidden className="size-4" />
            {messages.trackingStatus[status]}
          </button>
        );
      })}
    </div>
  );
}

// The bar's three places, in the order of the thumb: the decision most often taken last, on the right.
const BAR_STATUSES = ["dismissed", "applied", "interested"] as const satisfies readonly TrackingStatus[];

/**
 * The phone's triage bar, fixed at the bottom of the screen: the three statuses the offer can move
 * to, the current one (shown in the banner) replaced by "To review" in its place, so each button
 * keeps its place from one offer to the next. "Interested" is filled while the offer waits to be
 * sorted, the decision a sorting starts with. A decision that could not be saved says so above
 * the buttons, where the eye is.
 */
export function TrackingStatusBar({
  value,
  onChange,
  failure,
}: {
  value: TrackingStatus;
  onChange: (status: TrackingStatus) => void;
  failure: string | null;
}) {
  const messages = useMessages();
  return (
    // The page's colour, not the card's: the bar stands apart from the offer it covers, with no shadow.
    <div className="fixed inset-x-0 bottom-0 z-20 flex flex-col gap-2 rounded-t-[28px] bg-background px-4 pt-3 pb-[max(1rem,env(safe-area-inset-bottom))]">
      {failure && (
        <p role="alert" className="text-sm text-destructive">
          {failure}
        </p>
      )}
      <div role="group" aria-label={messages.trackingStatus.label} className="flex gap-2">
        {BAR_STATUSES.map((place) => {
        const status = place === value ? "to_review" : place;
        const Icon = statusIcons[status];
        return (
          <Button
            key={place}
            variant={status === "interested" && value === "to_review" ? "default" : "outline"}
            className="h-12 min-w-0 flex-auto gap-1.5 px-2 text-[15px]"
            onClick={() => onChange(status)}
          >
            <Icon aria-hidden />
            <span className="truncate">{messages.trackingStatus[status]}</span>
          </Button>
          );
        })}
      </div>
    </div>
  );
}
