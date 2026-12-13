import { renderHook } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { ApiError, api, expectNoContent, unwrap } from "@/api/client";
import { useSignedOut } from "@/lib/session";
import { answerApi, json, sentRequests } from "@/test/fake-api";

describe("the API client", () => {
  it("calls the API behind the interface's own address, with the session's cookie", async () => {
    answerApi(() => json({ time_zone: null }));
    // The fake API answers only under /api/ (src/test/fake-api.ts).
    await unwrap(api.GET("/me"));
    const [request] = sentRequests;
    expect(new URL(request?.url ?? "").origin).toBe(window.location.origin);
    expect(request?.credentials).toBe("same-origin");
  });

  it("gives the data of an answer", async () => {
    answerApi(() => json({ time_zone: "Europe/Paris" }));
    await expect(unwrap(api.GET("/me"))).resolves.toEqual({ time_zone: "Europe/Paris" });
  });

  it("turns a refusal into an ApiError with the API's message and the problem of each field", async () => {
    const issues = [{ field: "identity.name", message: "Field required" }];
    answerApi(() => json({ detail: "invalid profile", source: "profile", issues }, 422));
    const failure = unwrap(api.PUT("/profile", { body: {} as never }));
    await expect(failure).rejects.toMatchObject({ status: 422, message: "invalid profile", issues });
    await expect(failure).rejects.toBeInstanceOf(ApiError);
  });

  it("takes an answer without a body, and turns its refusal into an ApiError", async () => {
    const markOpened = () => api.PUT("/offers/{offer_id}/opened", { params: { path: { offer_id: "o1" } } });
    answerApi(() => new Response(null, { status: 204 }));
    await expect(expectNoContent(markOpened())).resolves.toBeUndefined();

    answerApi(() => json({ detail: "no offer o1" }, 404));
    await expect(expectNoContent(markOpened())).rejects.toMatchObject({ status: 404, message: "no offer o1" });
  });

  it("goes back to the sign-in page when the API no longer accepts the session", async () => {
    const signedOut = renderHook(() => useSignedOut());
    expect(signedOut.result.current).toBe(false);
    answerApi(() => json({ detail: "sign-in required" }, 401));
    await expect(unwrap(api.GET("/me"))).rejects.toMatchObject({ status: 401 });
    signedOut.rerender();
    expect(signedOut.result.current).toBe(true);
  });
});
