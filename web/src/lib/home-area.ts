/** The home area of hybrid and onsite work: when a profile needs it, and the distances offered. */
import type { Schemas } from "@/api/client";

// What a commute to a large city's suburbs takes; the user changes it.
export const DEFAULT_RADIUS_KM = 30;
// The distances offered, up to a weekly train ride (the API accepts 500 km at most).
export const RADII_KM = [5, 10, 20, 30, 50, 75, 100, 150, 200, 300, 500];

/** Whether the modes accepted take the user somewhere, hybrid or on site: a run then needs the
 * home area. */
export function acceptsWorkOnSite(accepted: Schemas["RemotePolicy"][]) {
  return accepted.includes("hybrid") || accepted.includes("onsite");
}
