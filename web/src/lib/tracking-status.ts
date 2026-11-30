import { Circle, Send, Star, X, type LucideIcon } from "lucide-react";

import type { Schemas } from "@/api/client";

/** The user's decision on an offer, distinct from the pipeline's `status` (docs/interface.md, Offers). */
export const TRACKING_STATUSES = ["to_review", "interested", "applied", "dismissed"] as const;

export type TrackingStatus = (typeof TRACKING_STATUSES)[number];

/** Each status's icon, in the controls and on an archived offer's row. */
export const TRACKING_STATUS_ICONS: Record<TrackingStatus, LucideIcon> = {
  to_review: Circle,
  interested: Star,
  applied: Send,
  dismissed: X,
};

/**
 * The inbox's tabs: each status's current offers, then the archive, whatever their status: an offer
 * goes there on its own some days after a run found it (the user's preference), or by hand once the
 * user applied to it.
 */
export const INBOX_TABS = [...TRACKING_STATUSES, "archived"] as const satisfies readonly (keyof Schemas["Inbox"]["counts"])[];

export type InboxTab = (typeof INBOX_TABS)[number];

/** Why the user dismissed an offer, in the order the interface offers them. */
export const DISMISSAL_REASONS = ["rate", "work_mode", "contract", "stack", "seniority", "trade", "client", "unavailable", "unclear", "other"] as const satisfies readonly NonNullable<
  Schemas["Tracking"]["reason"]
>[];

export type DismissalReason = (typeof DISMISSAL_REASONS)[number];
