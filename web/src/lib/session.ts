/**
 * Whether this browser holds the app's session. The session is a cookie the page cannot read (the
 * API's `/session` sets it), so the interface learns of it from the API's answers: `GET /me`
 * answering means it holds, and any `401` means it ended (it expired, the password changed, this
 * browser signed out), which the API client reports here (api/client.ts).
 */
import { useSyncExternalStore } from "react";

let signedOut = false;
const listeners = new Set<() => void>();

function setSignedOut(value: boolean): void {
  if (signedOut === value) return;
  signedOut = value;
  for (const listener of listeners) listener();
}

/** The API refused the session: back to the sign-in page. */
export function reportSignedOut(): void {
  setSignedOut(true);
}

/** The app's password was accepted: the pages again. */
export function reportSignedIn(): void {
  setSignedOut(false);
}

function subscribe(listener: () => void): () => void {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

/** Whether the API refused the session since it was last opened. */
export function useSignedOut(): boolean {
  return useSyncExternalStore(subscribe, () => signedOut);
}
