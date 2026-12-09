import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { renderHook, waitFor } from "@testing-library/react";
import type { ReactNode } from "react";
import { describe, expect, it } from "vitest";

import { browserTimeZone, timeZoneChoices, useTimeZoneSync } from "@/lib/time-zone";
import { answerApi, json, sentRequests } from "@/test/fake-api";

function wrapper({ children }: { children: ReactNode }) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } });
  return <QueryClientProvider client={client}>{children}</QueryClientProvider>;
}

describe("the user's time zone", () => {
  it("saves this browser's when none is saved yet", async () => {
    answerApi(async (request) =>
      request.method === "PATCH" ? json({ time_zone: (await request.json()).time_zone }) : json({ language: "en", time_zone: null }),
    );
    renderHook(() => useTimeZoneSync(), { wrapper });
    await waitFor(() => expect(sentRequests.some((request) => request.method === "PATCH")).toBe(true));
    const saved = sentRequests.find((request) => request.method === "PATCH");
    expect(new URL(saved?.url ?? "").pathname).toBe("/settings");
    expect(await saved?.json()).toEqual({ time_zone: browserTimeZone() });
  });

  it("keeps the saved one, whatever the browser's", async () => {
    answerApi(() => json({ language: "en", time_zone: "Pacific/Auckland" }));
    const { result } = renderHook(() => useTimeZoneSync(), { wrapper });
    await waitFor(() => expect(sentRequests.length).toBeGreaterThan(0));
    expect(result.current).toBeUndefined();
    expect(sentRequests.every((request) => request.method === "GET")).toBe(true);
  });

  it("saves none on a demo, whose settings every visitor shares", async () => {
    answerApi(() => json({ language: null, time_zone: null, demo: true }));
    renderHook(() => useTimeZoneSync(), { wrapper });
    await waitFor(() => expect(sentRequests.length).toBeGreaterThan(0));
    await new Promise((resolve) => setTimeout(resolve, 20));
    expect(sentRequests.every((request) => request.method === "GET")).toBe(true);
  });

  it("offers every zone the browser knows, UTC and the saved one among them", () => {
    const choices = timeZoneChoices("Asia/Calcutta");
    expect(choices).toContain("UTC");
    expect(choices).toContain("Asia/Calcutta"); // an older name, which a browser may report
    expect(choices).toContain("Europe/Paris");
  });
});
