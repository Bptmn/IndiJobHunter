import { describe, expect, it } from "vitest";

import { ApiError } from "@/api/client";
import { en as messages } from "@/i18n/en";
import { errorText } from "@/lib/error-text";

describe("errorText", () => {
  it("says in the interface's words what the API's status means", () => {
    expect(errorText(new ApiError(429, "limit reached"), "fallback")).toBe(messages.errors.limitReached);
    expect(errorText(new ApiError(409, "a run is in progress"), "fallback")).toBe(messages.errors.runInProgress);
    expect(errorText(new ApiError(503, "unavailable"), "fallback")).toBe(messages.errors.unavailable);
  });

  it("says what to do when the model provider refuses the app's key or credit", () => {
    expect(errorText(new ApiError(502, "key refused", [], "model_key_refused"), "fallback")).toBe(messages.errors.modelKeyRefused);
    expect(errorText(new ApiError(502, "no credit", [], "model_credits_exhausted"), "fallback")).toBe(messages.errors.modelCreditsExhausted);
    expect(errorText(new ApiError(502, "the step failed"), "fallback")).toBe("fallback");
  });

  it("falls back to the screen's own text, never the API's English message", () => {
    expect(errorText(new ApiError(500, "boom"), "La page a échoué.")).toBe("La page a échoué.");
    expect(errorText(new TypeError("Failed to fetch"), "La page a échoué.")).toBe("La page a échoué.");
  });
});
