import { cn } from "@/lib/utils";
import { useMessages } from "@/i18n";

// A score (0-100) is drawn on a fixed scale, the same for everyone, so the colour reads like a
// grade: from HIGH_SCORE the badge is filled; from MID_SCORE it is still worth a look.
type ScoreBand = "high" | "mid" | "low";

export const HIGH_SCORE = 80;
export const MID_SCORE = 60;

function scoreBand(score: number): ScoreBand {
  if (score >= HIGH_SCORE) return "high";
  return score >= MID_SCORE ? "mid" : "low";
}

// High scores are filled; the others are a ring on the card colour, so they stay visible on any
// surface, tinted ones included.
const bandClasses: Record<ScoreBand, string> = {
  high: "bg-primary text-primary-foreground",
  mid: "bg-card text-brand ring-2 ring-inset ring-brand",
  low: "bg-card text-muted-foreground ring-2 ring-inset ring-score-ring-low",
};

const sizeClasses = {
  md: "size-12 text-base",
  lg: "size-14 text-[19px]",
};

export function ScoreBadge({
  score,
  size = "md",
  className,
}: {
  score: number;
  size?: keyof typeof sizeClasses;
  className?: string;
}) {
  const messages = useMessages();
  return (
    <span
      role="img"
      aria-label={messages.score.label(score)}
      className={cn(
        "inline-flex shrink-0 items-center justify-center rounded-full font-bold tabular-nums",
        bandClasses[scoreBand(score)],
        sizeClasses[size],
        className,
      )}
    >
      {score}
    </span>
  );
}
