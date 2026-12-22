import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, renderHook, waitFor } from "@testing-library/react";
import type { ReactNode } from "react";
import { describe, expect, it } from "vitest";

import {
  useEndOnboarding,
  useImportLinkedinPdf,
  useInbox,
  useKeywordsProposal,
  useLastKeywordsProposal,
  useLastRun,
  useMarkOpened,
  useProposeKeywordsAhead,
  useSaveTracking,
  useSourceName,
  useStartOwnProfile,
} from "@/lib/queries";
import { NO_FILTERS } from "@/lib/inbox-filters";
import { answerApi, json, sentRequests } from "@/test/fake-api";

function wrapper({ children }: { children: ReactNode }) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } });
  return <QueryClientProvider client={client}>{children}</QueryClientProvider>;
}

const AT = "2026-10-29T07:00:00Z";

describe("the queries and actions of the screens", () => {
  it("reads the inbox of one tracking status with its filters and its search", async () => {
    answerApi(() => json({ offers: [], counts: {}, filter_counts: {} }));
    const { result } = renderHook(
      () =>
        useInbox("to_review", {
          period: "7d",
          workModes: ["full_remote", "hybrid"],
          countries: ["FR"],
          contracts: ["unknown"],
          pay: ["fixed_price"],
          durations: ["long", "unknown"],
          workloads: ["full_time"],
          sources: ["codeur", "free_work"],
        }, "kube sécu"),
      { wrapper },
    );
    await waitFor(() => expect(result.current.isSuccess).toBe(true));
    const url = new URL(sentRequests[0]?.url ?? "");
    expect(url.pathname).toBe("/offers");
    expect(url.searchParams.getAll("tracking")).toEqual(["to_review"]);
    expect(url.searchParams.get("period")).toBe("7d");
    expect(url.searchParams.getAll("work_mode")).toEqual(["full_remote", "hybrid"]);
    expect(url.searchParams.getAll("country")).toEqual(["FR"]);
    expect(url.searchParams.getAll("contract")).toEqual(["unknown"]);
    expect(url.searchParams.getAll("pay")).toEqual(["fixed_price"]);
    expect(url.searchParams.getAll("duration")).toEqual(["long", "unknown"]);
    expect(url.searchParams.getAll("workload")).toEqual(["full_time"]);
    expect(url.searchParams.getAll("source")).toEqual(["codeur", "free_work"]);
    expect(url.searchParams.get("search")).toBe("kube sécu");
  });

  it("sends no filter when none is chosen", async () => {
    answerApi(() => json({ offers: [], counts: {}, filter_counts: {} }));
    const { result } = renderHook(() => useInbox("to_review", NO_FILTERS, ""), { wrapper });
    await waitFor(() => expect(result.current.isSuccess).toBe(true));
    const sent = new URL(sentRequests[0]?.url ?? "").searchParams;
    expect(["period", "work_mode", "country", "contract", "pay", "duration", "workload", "source"].some((name) => sent.has(name))).toBe(false);
  });

  it("records that an offer is opened, and stops marking it new at once", async () => {
    answerApi(() => new Response(null, { status: 204 }));
    const client = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } });
    // The inbox is read a page at a time: the mark leaves the offer on whichever page holds it.
    const page = { offers: [{ offer_id: "o1", is_new: true }, { offer_id: "o2", is_new: true }], total: 2, counts: {}, filter_counts: {} };
    const inbox = { pages: [page], pageParams: [0] };
    client.setQueryData(["inbox", "to_review", NO_FILTERS], inbox);
    const { result } = renderHook(() => useMarkOpened(), {
      wrapper: ({ children }) => <QueryClientProvider client={client}>{children}</QueryClientProvider>,
    });
    await act(() => result.current.mutateAsync("o1"));
    const [request] = sentRequests;
    expect(request?.method).toBe("PUT");
    expect(new URL(request?.url ?? "").pathname).toBe("/offers/o1/opened");
    const offers = client.getQueryData<typeof inbox>(["inbox", "to_review", NO_FILTERS])?.pages[0]?.offers;
    expect(offers?.map((offer) => offer.is_new)).toEqual([false, true]);
  });

  it("saves the decision on an offer with its note", async () => {
    answerApi(() => json({ status: "interested", note: "à relancer", updated_at: AT }));
    const { result } = renderHook(() => useSaveTracking(), { wrapper });
    await act(() => result.current.mutateAsync({ offerId: "o1", status: "interested", note: "à relancer" }));
    const [request] = sentRequests;
    expect(request?.method).toBe("PUT");
    expect(new URL(request?.url ?? "").pathname).toBe("/offers/o1/tracking");
    expect(await request?.json()).toEqual({ status: "interested", reason: null, note: "à relancer" });
  });

  it("follows the run going", async () => {
    answerApi(() => json({ run_id: "r1", state: "running", started_at: AT, stage: "collect_offers" }));
    const { result } = renderHook(() => useLastRun(), { wrapper });
    await waitFor(() => expect(result.current.data?.stage).toBe("collect_offers"));
    expect(new URL(sentRequests[0]?.url ?? "").pathname).toBe("/last-run");
  });

  it("names a source as its module does, by its id until the sources are read", async () => {
    answerApi(() => json([{ name: "free_work", display_name: "Free-Work", logo: null, logo_on_dark: null }]));
    const { result } = renderHook(() => useSourceName(), { wrapper });
    expect(result.current("free_work")).toBe("free_work");
    await waitFor(() => expect(result.current("free_work")).toBe("Free-Work"));
    expect(result.current("unknown_board")).toBe("unknown_board");
  });

  it("asks for the keywords ahead once the profile says what the user looks for, and again when it changed", async () => {
    const proposal = { keywords: ["dbt"], title_exclusions: [], looking_for: "Data platforms", avoid: "" };
    answerApi((request) => json(new URL(request.url).pathname === "/profile/keywords/proposal" ? null : proposal));
    const { result } = renderHook(
      () => ({ ahead: useProposeKeywordsAhead(), last: useLastKeywordsProposal(), proposal: useKeywordsProposal().data }),
      { wrapper },
    );
    const generated = () => sentRequests.filter((request) => new URL(request.url).pathname === "/profile/keywords/generate").length;

    await act(() => result.current.ahead({ looking_for: "", avoid: "" }));
    expect(generated()).toBe(0); // nothing to propose from yet
    await act(() => result.current.ahead({ looking_for: "Data platforms", avoid: "" }));
    await waitFor(() => expect(result.current.proposal).toEqual(proposal));
    expect(result.current.last).toEqual({ pending: false, error: null });
    await act(() => result.current.ahead({ looking_for: "Data platforms ", avoid: "" }));
    expect(generated()).toBe(1); // the same texts: the suggestions stand
    await act(() => result.current.ahead({ looking_for: "Data platforms", avoid: "Reporting only" }));
    await waitFor(() => expect(generated()).toBe(2));
  });

  it("asks nothing ahead when the proposal the API kept, before a reload, read the same texts", async () => {
    const kept = { keywords: ["dbt"], title_exclusions: [], looking_for: "Data platforms", avoid: "- Reporting only" };
    answerApi(() => json(kept));
    const { result } = renderHook(() => ({ ahead: useProposeKeywordsAhead(), proposal: useKeywordsProposal().data }), { wrapper });
    await act(() => result.current.ahead({ looking_for: "Data platforms", avoid: "- Reporting only" }));
    await waitFor(() => expect(result.current.proposal).toEqual(kept));
    expect(sentRequests.map((request) => new URL(request.url).pathname)).not.toContain("/profile/keywords/generate");
  });

  it("drops the keywords asked ahead that land once the onboarding ended", async () => {
    const late = { keywords: ["late"], title_exclusions: [], looking_for: "Data platforms", avoid: "" };
    let answerLate: () => void = () => {};
    answerApi((request) => {
      const path = new URL(request.url).pathname;
      if (path === "/profile/keywords/generate") return new Promise((resolve) => (answerLate = () => resolve(json(late))));
      if (path === "/onboarding") return json({ step: null });
      return json(null);
    });
    const { result } = renderHook(
      () => ({ ahead: useProposeKeywordsAhead(), end: useEndOnboarding(), last: useLastKeywordsProposal(), proposal: useKeywordsProposal().data }),
      { wrapper },
    );
    await act(() => result.current.ahead({ looking_for: "Data platforms", avoid: "" }));
    await waitFor(() => expect(result.current.last.pending).toBe(true));

    act(() => result.current.end()); // the onboarding's last screen
    await act(async () => answerLate());
    await waitFor(() => expect(result.current.last).toEqual({ pending: false, error: null }));
    expect(result.current.proposal).toBeNull();
    const ended = sentRequests.find((request) => request.method === "PUT" && new URL(request.url).pathname === "/onboarding");
    expect(await ended?.json()).toEqual({ step: null });

    // A proposal asked afterwards, on the Keywords page, shows as before.
    const asked = { keywords: ["dbt"], title_exclusions: [], looking_for: "Data platforms", avoid: "" };
    answerApi(() => json(asked));
    await act(() => result.current.ahead({ looking_for: "Data platforms", avoid: "" }));
    await waitFor(() => expect(result.current.proposal).toEqual(asked));
  });

  it("starts from the user's own identity and countries, its onboarding then on the search criteria", async () => {
    answerApi(() => new Response(null, { status: 204 }));
    const client = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } });
    const { result } = renderHook(() => useStartOwnProfile(), {
      wrapper: ({ children }: { children: ReactNode }) => <QueryClientProvider client={client}>{children}</QueryClientProvider>,
    });
    const identity = { name: "Alex Martin", title: "Data engineer", summary: "Pipelines.", skills: ["dbt"], languages: ["fr"] };
    await act(() => result.current.mutateAsync({ identity, countries: ["FR"], residence_country: "FR", looking_for: "", avoid: "" }));
    const [request] = sentRequests;
    expect(new URL(request?.url ?? "").pathname).toBe("/onboarding/own-profile");
    expect(await request?.json()).toEqual({ identity, countries: ["FR"], residence_country: "FR", looking_for: "", avoid: "" });
    // The page the next step opens finds it at once, before any answer of the API.
    expect(client.getQueryData(["onboarding"])).toEqual({ step: "criteria" });
  });

  it("sends the LinkedIn PDF in base64 with what the user looks for", async () => {
    const identity = { name: "Sam Lee", title: "", summary: "", skills: [], experiences: [], languages: ["en"] };
    answerApi(() => json({ identity, cost: { step: "profile_import", model: "m" } }));
    const { result } = renderHook(() => useImportLinkedinPdf(), { wrapper });
    const pdf = new File(["%PDF-1.4 profile"], "Profile.pdf", { type: "application/pdf" });
    const imported = await act(() => result.current.mutateAsync({ pdf, lookingFor: "Missions data." }));
    expect(imported.identity.name).toBe("Sam Lee");
    const [request] = sentRequests;
    expect(new URL(request?.url ?? "").pathname).toBe("/identity/from-linkedin-pdf");
    expect(await request?.json()).toEqual({ pdf_base64: btoa("%PDF-1.4 profile"), looking_for: "Missions data." });
  });
});
