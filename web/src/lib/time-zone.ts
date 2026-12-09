/**
 * The user's time zone, kept with the settings: the daily run's time and the offers new today
 * follow it (docs/parameters.md, "The settings"). Until one is saved, the API keeps to UTC, so the
 * first browser signed in saves its own; the Settings page changes it.
 */
import { useEffect } from "react";

import { useSaveTimeZone, useUser } from "@/lib/queries";

/** This browser's time zone, an IANA name (`Europe/Paris`), or null when it does not say. */
export function browserTimeZone(): string | null {
  try {
    return Intl.DateTimeFormat().resolvedOptions().timeZone || null;
  } catch {
    return null;
  }
}

/** Every time zone the browser knows, by name, with UTC and the saved one, which a browser may
 * name otherwise (an older name of the same zone). */
export function timeZoneChoices(saved: string | null | undefined): string[] {
  const known = typeof Intl.supportedValuesOf === "function" ? Intl.supportedValuesOf("timeZone") : [];
  const choices = new Set([...known, "UTC"]);
  if (saved) choices.add(saved);
  return [...choices].sort((a, b) => a.localeCompare(b));
}

/** Once the user is loaded and has no time zone yet: save this browser's. A demo, whose settings
 * every visitor shares, keeps to UTC. */
export function useTimeZoneSync(): void {
  const user = useUser();
  const save = useSaveTimeZone();
  const loaded = user.isSuccess;
  const saved = user.data?.time_zone;
  const demo = user.data?.demo ?? false;
  const saveTimeZone = save.mutate;
  useEffect(() => {
    if (!loaded || saved || demo) return;
    const zone = browserTimeZone();
    // A name the API does not know is refused: the API then keeps to UTC, and the Settings page
    // offers the choice.
    if (zone) saveTimeZone(zone);
    // Only when the user arrives: once saved, the Settings page changes it.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [loaded, saved]);
}
