import { ApiError } from "@/api/client";
import { messages } from "@/messages";

/**
 * What to tell the user when a request fails. The API's own messages are written for its logs and
 * other clients: the interface shows a text of its own, for the user, chosen by the
 * status, or by the reason the model provider refused the app's account, which retrying never
 * mends. Called while a component renders.
 */
export function errorText(error: Error | null, fallback: string): string {
  if (error instanceof ApiError) {
    if (error.accountRefusal === "model_key_refused") return messages.errors.modelKeyRefused;
    if (error.accountRefusal === "model_credits_exhausted") return messages.errors.modelCreditsExhausted;
    if (error.status === 429) return messages.errors.limitReached;
    if (error.status === 409) return messages.errors.runInProgress;
    if (error.status === 503) return messages.errors.unavailable;
  }
  return fallback;
}
