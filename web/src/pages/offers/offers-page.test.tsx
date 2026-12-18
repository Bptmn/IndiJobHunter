import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { Link, MemoryRouter, useLocation, useNavigate } from "react-router";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { TooltipProvider } from "@/components/ui/tooltip";
import { messages } from "@/messages";
import { OffersPage } from "@/pages/offers/offers-page";
import { user } from "@/test/user";
import { answerApi, json, sentRequests } from "@/test/fake-api";

const published = new Date().toISOString();

function inboxOffer(offerId: string, title: string, score: number) {
  return {
    offer_id: offerId,
    title,
    score,
    published_at: published,
    sources: ["codeur"],
    client: null,
    daily_rate_min: null,
    daily_rate_max: null,
    budget_min: null,
    budget_max: null,
    duration: null,
    remote_policy: "full_remote",
    tracking: "to_review",
    is_new: true,
    archived: false,
  };
}

// Two offers a run found today, neither opened yet; the fake API remembers which one is opened.
let offers = [inboxOffer("o1", "First offer", 80), inboxOffer("o2", "Second offer", 70)];

function detailOf(offerId: string) {
  const summary = offers.find((offer) => offer.offer_id === offerId);
  return {
    offer: {
      offer_id: offerId,
      run_id: "run-1",
      title: summary?.title,
      published_at: published,
      sources: ["codeur"],
      urls_by_source: {},
      candidate: { candidate_id: offerId, source: "codeur", title: summary?.title, text: "An offer.", published_at: published, facts: {} },
      status: "qualified",
      score: { score: summary?.score, criteria: [] },
    },
    summary,
    tracking: { status: "to_review", reason: null, note: null, updated_at: null },
  };
}

function renderInbox(answer: (request: Request) => Response | Promise<Response> = answerInbox, entries = ["/offers"]) {
  offers = offers.map((offer) => ({ ...offer, is_new: true }));
  answerApi(answer);
  const client = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } });
  render(
    <QueryClientProvider client={client}>
      <TooltipProvider>
        <MemoryRouter initialEntries={entries} initialIndex={entries.length - 1}>
          <OffersPage />
          <Elsewhere />
        </MemoryRouter>
      </TooltipProvider>
    </QueryClientProvider>,
  );
  return client;
}

/** What the app around the page does: its address, the menu's link to Offers, the browser's back. */
function Elsewhere() {
  const location = useLocation();
  const navigate = useNavigate();
  return (
    <>
      <p data-testid="address">{`${location.pathname}${location.search}`}</p>
      <Link to="/offers">Menu offers</Link>
      <button type="button" onClick={() => void navigate(-1)}>
        Browser back
      </button>
    </>
  );
}

/** The fake API's answers: the inbox, each offer, and what the page reads beside them. */
function answerInbox(request: Request): Response {
  const path = new URL(request.url).pathname;
  if (path === "/profile") return json({ identity: { name: "Sam Example" } });
  if (path === "/offers") {
    return json({
      offers,
      total: offers.length,
      counts: { to_review: 2, interested: 0, applied: 0, dismissed: 0, archived: 0 },
      filter_counts: { period: {}, work_mode: {}, country: [], contract: {}, pay: {}, source: [] },
    });
  }
  if (path.endsWith("/opened")) {
    const offerId = path.split("/")[2];
    offers = offers.map((offer) => (offer.offer_id === offerId ? { ...offer, is_new: false } : offer));
    return new Response(null, { status: 204 });
  }
  if (path.startsWith("/offers/")) return json(detailOf(path.split("/")[2] ?? ""));
  if (path === "/last-run") return json(null);
  if (path === "/me") return json(user());
  return json([]);
}

// jsdom lays nothing out: the inbox is told it is wide enough for the list and the detail side by side.
beforeEach(() => {
  vi.stubGlobal("matchMedia", (query: string) => ({
    matches: query.includes("min-width"),
    media: query,
    addEventListener() {},
    removeEventListener() {},
  }));
  Element.prototype.scrollTo = () => {};
});

const opened = () => sentRequests.filter((request) => request.method === "PUT" && new URL(request.url).pathname.endsWith("/opened"));

describe("the New mark in the inbox", () => {
  it("stays on the offer shown first on its own, and leaves the one the user clicks", async () => {
    renderInbox();
    const second = await screen.findByRole("button", { name: new RegExp(`${messages.offers.newOffer} Second offer`) });
    // The first offer opens in the detail without a click: it stays new.
    await screen.findByRole("heading", { name: "First offer" });
    expect(opened()).toHaveLength(0);

    fireEvent.click(second);
    await waitFor(() => expect(opened().map((request) => new URL(request.url).pathname)).toEqual(["/offers/o2/opened"]));
    expect(screen.queryByRole("button", { name: new RegExp(`${messages.offers.newOffer} Second offer`) })).toBeNull();
    expect(screen.getByRole("button", { name: new RegExp(`${messages.offers.newOffer} First offer`) })).toBeTruthy();
  });
});

describe("a refresh that fails", () => {
  it("keeps the offers and the one open on screen", async () => {
    const client = renderInbox();
    await screen.findByRole("heading", { name: "First offer" });

    // The API goes down (a redeployment while the tab was in the background), then the tab comes back.
    answerApi(() => json({ detail: "down" }, 502));
    await act(() => client.refetchQueries());
    // The page hears of the failure on the next task, as TanStack Query notifies its observers.
    await act(() => new Promise((resolve) => setTimeout(resolve, 0)));

    expect(screen.queryByText(messages.offers.loadFailed)).toBeNull();
    expect(screen.getByRole("heading", { name: "First offer" })).toBeTruthy();
    expect(screen.getByRole("button", { name: /Second offer/ })).toBeTruthy();
  });

  it("keeps saying an empty inbox is empty", async () => {
    const empty = { offers: [], counts: { to_review: 0, interested: 0, applied: 0, dismissed: 0 }, filter_counts: { period: {}, work_mode: {}, country: [], contract: {}, pay: {}, source: [] } };
    const client = renderInbox((request) => (new URL(request.url).pathname === "/offers" ? json(empty) : answerInbox(request)));
    expect(await screen.findByText(messages.offers.empty)).toBeTruthy();

    answerApi(() => json({ detail: "down" }, 502));
    await act(() => client.refetchQueries());
    await act(() => new Promise((resolve) => setTimeout(resolve, 0)));

    expect(screen.getByText(messages.offers.empty)).toBeTruthy();
  });
});

describe("on a phone", () => {
  it("lists the statuses as tabs with their counts, then the filters", async () => {
    // Narrower than 768 px: every max-width query matches, no min-width one.
    vi.stubGlobal("matchMedia", (query: string) => ({ matches: query.includes("max-width"), media: query, addEventListener() {}, removeEventListener() {} }));
    renderInbox();

    const tabs = await screen.findByRole("group", { name: messages.offers.filters });
    await waitFor(() =>
      expect(within(tabs).getAllByRole("button").map((tab) => tab.textContent)).toEqual([
        `${messages.trackingStatus.to_review} (2)`,
        `${messages.trackingStatus.interested} (0)`,
        `${messages.trackingStatus.applied} (0)`,
        `${messages.trackingStatus.dismissed} (0)`,
        `${messages.offers.archivedTab} (0)`,
      ]),
    );
    expect(screen.getByRole("button", { name: messages.offers.filterButton })).toBeTruthy();
  });
});

describe("the lowest score shown", () => {
  // The settings the inbox reads, and how the fake API saves a change to them.
  function answerWithSettings(saved: { min_score_shown: number }) {
    return async (request: Request) => {
      if (new URL(request.url).pathname !== "/settings") return answerInbox(request);
      if (request.method === "PATCH") Object.assign(saved, await request.json());
      return json(saved);
    };
  }
  // The button beside the filters, which writes the score; clicked, it opens the slider.
  const minScoreButton = (score: number) => ({ name: `${messages.offers.minScore.short}: ${score}` });
  async function openSlider(score: number) {
    fireEvent.click(await screen.findByRole("button", minScoreButton(score)));
    return screen.findByRole("slider", { name: messages.offers.minScore.label });
  }
  const inboxReads = () => sentRequests.filter((request) => request.method === "GET" && new URL(request.url).pathname === "/offers").length;

  it("is a button beside the filters that opens a slider, saved once moved, and the inbox read again", async () => {
    renderInbox(answerWithSettings({ min_score_shown: 60 }));
    const slider = await openSlider(60);
    expect(slider.getAttribute("aria-valuemin")).toBe("50");
    expect(slider.getAttribute("aria-valuenow")).toBe("60");
    expect(slider.getAttribute("aria-valuetext")).toBe(messages.score.label(60));
    await waitFor(() => expect(inboxReads()).toBeGreaterThan(0));
    const readsBefore = inboxReads();

    fireEvent.keyDown(slider, { key: "ArrowRight" });

    await expect.poll(() => sentRequests.some((request) => request.method === "PATCH")).toBe(true);
    const [write] = sentRequests.filter((request) => request.method === "PATCH");
    expect(await write.json()).toEqual({ min_score_shown: 65 });
    await waitFor(() => expect(inboxReads()).toBeGreaterThan(readsBefore));
    expect(slider.getAttribute("aria-valuenow")).toBe("65");
    expect(screen.getByRole("button", minScoreButton(65))).toBeTruthy();
  });

  it("is not on the other tabs, where it would hide nothing", async () => {
    renderInbox(answerWithSettings({ min_score_shown: 60 }));
    await screen.findByRole("button", minScoreButton(60));
    const tabs = screen.getByRole("group", { name: messages.offers.filters });
    fireEvent.click(within(tabs).getByRole("button", { name: new RegExp(`^${messages.trackingStatus.interested}`) }));

    await waitFor(() => expect(screen.queryByRole("button", minScoreButton(60))).toBeNull());
  });

  it("saves a move back to the stored score made while a save travels", async () => {
    const saved = { min_score_shown: 60 };
    const writes: number[] = [];
    let answerFirst = () => {};
    renderInbox(async (request) => {
      if (new URL(request.url).pathname !== "/settings") return answerInbox(request);
      if (request.method !== "PATCH") return json(saved);
      const body = (await request.json()) as { min_score_shown: number };
      writes.push(body.min_score_shown);
      // The first save is slow: the second move happens while it travels.
      if (writes.length === 1) await new Promise<void>((resolve) => (answerFirst = resolve));
      Object.assign(saved, body);
      return json(saved);
    });
    const slider = await openSlider(60);
    fireEvent.keyDown(slider, { key: "ArrowRight" });
    await waitFor(() => expect(writes).toEqual([65]));
    fireEvent.keyDown(slider, { key: "ArrowLeft" });
    answerFirst();

    await waitFor(() => expect(writes).toEqual([65, 60]));
    await waitFor(() => expect(saved.min_score_shown).toBe(60));
    expect(slider.getAttribute("aria-valuenow")).toBe("60");
  });

  it("is beside the filters on a phone too, once", async () => {
    vi.stubGlobal("matchMedia", (query: string) => ({ matches: query.includes("max-width"), media: query, addEventListener() {}, removeEventListener() {} }));
    renderInbox(answerWithSettings({ min_score_shown: 60 }));
    await screen.findByRole("button", minScoreButton(60));
    expect(screen.getAllByRole("button", minScoreButton(60))).toHaveLength(1);
  });

  // An empty "To review" list, the lowest score shown at `score`.
  function renderEmptyInbox(score: number) {
    const saved = { min_score_shown: score };
    const empty = { offers: [], total: 0, counts: { to_review: 0, interested: 0, applied: 0, dismissed: 0, archived: 0 }, filter_counts: { period: {}, work_mode: {}, country: [], contract: {}, pay: {}, source: [] } };
    renderInbox(async (request) => {
      const path = new URL(request.url).pathname;
      if (path === "/offers") return json(empty);
      if (path !== "/settings") return answerInbox(request);
      if (request.method === "PATCH") Object.assign(saved, await request.json());
      return json(saved);
    });
    return saved;
  }

  it("says under an empty list that it may be hiding offers, and lowers it to 50", async () => {
    const saved = renderEmptyInbox(75);
    expect(await screen.findByText(messages.offers.minScore.mayHide(75))).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: messages.offers.minScore.lower }));

    await waitFor(() => expect(saved.min_score_shown).toBe(50));
    const [write] = sentRequests.filter((request) => request.method === "PATCH");
    expect(await write.json()).toEqual({ min_score_shown: 50 });
    await waitFor(() => expect(screen.queryByText(messages.offers.minScore.mayHide(75))).toBeNull());
    // Its button gone, the focus is on the list, not lost on the page.
    expect(document.activeElement).toBe(screen.getByRole("region", { name: messages.pages.offers }));
  });

  it("says nothing under the empty list of another tab, where it hides nothing", async () => {
    renderEmptyInbox(75);
    await screen.findByText(messages.offers.minScore.mayHide(75));
    const tabs = screen.getByRole("group", { name: messages.offers.filters });
    fireEvent.click(within(tabs).getByRole("button", { name: new RegExp(`^${messages.trackingStatus.interested}`) }));

    await waitFor(() => expect(screen.queryByRole("button", minScoreButton(75))).toBeNull());
    expect(screen.queryByText(messages.offers.minScore.mayHide(75))).toBeNull();
  });

  it("keeps the note and says so when lowering the score fails", async () => {
    const empty = { offers: [], total: 0, counts: { to_review: 0, interested: 0, applied: 0, dismissed: 0, archived: 0 }, filter_counts: { period: {}, work_mode: {}, country: [], contract: {}, pay: {}, source: [] } };
    renderInbox(async (request) => {
      const path = new URL(request.url).pathname;
      if (path === "/offers") return json(empty);
      if (path !== "/settings") return answerInbox(request);
      return request.method === "PATCH" ? json({ detail: "down" }, 502) : json({ min_score_shown: 75 });
    });
    fireEvent.click(await screen.findByRole("button", { name: messages.offers.minScore.lower }));

    expect(await screen.findByText(messages.offers.minScore.saveFailed)).toBeTruthy();
    expect(screen.getByText(messages.offers.minScore.mayHide(75))).toBeTruthy();
  });

  it("says nothing more under an empty list while it is 50", async () => {
    renderEmptyInbox(50);
    await screen.findByRole("button", minScoreButton(50));
    expect(await screen.findByText(messages.offers.empty)).toBeTruthy();
    expect(screen.queryByRole("button", { name: messages.offers.minScore.lower })).toBeNull();
  });

  it("goes back to the saved score when the save fails, and says so, the slider closed or not", async () => {
    renderInbox(async (request) => {
      if (new URL(request.url).pathname !== "/settings") return answerInbox(request);
      return request.method === "PATCH" ? json({ detail: "down" }, 502) : json({ min_score_shown: 60 });
    });
    const slider = await openSlider(60);
    fireEvent.keyDown(slider, { key: "ArrowRight" });
    // Closed at once, before the answer: the failure is still said, beside the button.
    fireEvent.keyDown(slider, { key: "Escape" });
    await waitFor(() => expect(screen.queryByRole("slider", { name: messages.offers.minScore.label })).toBeNull());

    expect(await screen.findByText(messages.offers.minScore.saveFailed)).toBeTruthy();
    expect(screen.getByRole("button", minScoreButton(60))).toBeTruthy();
  });
});

describe("below a laptop's width", () => {
  // Narrower than 768 px: every max-width query matches, no min-width one.
  const narrow = () =>
    vi.stubGlobal("matchMedia", (query: string) => ({ matches: query.includes("max-width"), media: query, addEventListener() {}, removeEventListener() {} }));

  it("focuses the offer opened in place of the list, then its row on the way back", async () => {
    narrow();
    renderInbox();

    fireEvent.click(await screen.findByRole("button", { name: /Second offer/ }));
    const title = await screen.findByRole("heading", { name: "Second offer" });
    await waitFor(() => expect(document.activeElement).toBe(title));

    fireEvent.click(screen.getByRole("button", { name: messages.offers.back }));
    await waitFor(() => expect(document.activeElement).toBe(screen.getByRole("button", { name: /Second offer/ })));
  });

  it("focuses the list when the offer closed has left it", async () => {
    narrow();
    // Once decided, the offer leaves the list of its status.
    let decided = false;
    const client = renderInbox((request) => {
      if (!decided || new URL(request.url).pathname !== "/offers") return answerInbox(request);
      return json({
        offers: offers.filter((offer) => offer.offer_id !== "o2"),
        counts: { to_review: 1, interested: 1, applied: 0, dismissed: 0 },
        filter_counts: { period: {}, work_mode: {}, country: [], contract: {}, pay: {}, source: [] },
      });
    });

    fireEvent.click(await screen.findByRole("button", { name: /Second offer/ }));
    await screen.findByRole("heading", { name: "Second offer" });
    decided = true;
    await act(() => client.refetchQueries());
    fireEvent.click(screen.getByRole("button", { name: messages.offers.back }));
    await waitFor(() => expect(document.activeElement).toBe(screen.getByRole("region", { name: messages.pages.offers })));
  });

  it("leaves the list where it is when another status is chosen", async () => {
    narrow();
    renderInbox();
    await screen.findByRole("button", { name: /Second offer/ });
    const scrolled = vi.spyOn(window, "scrollTo");

    fireEvent.click(screen.getByRole("button", { name: `${messages.trackingStatus.interested} (0)` }));
    await waitFor(() => expect(screen.getByRole("button", { name: `${messages.trackingStatus.interested} (0)` }).getAttribute("aria-pressed")).toBe("true"));
    await screen.findByRole("button", { name: /Second offer/ });
    expect(scrolled).not.toHaveBeenCalled();
  });
});

describe("the archive", () => {
  it("keeps an offer open on a new status, unless it becomes an application", async () => {
    renderInbox((request) => {
      const path = new URL(request.url).pathname;
      if (path.endsWith("/tracking")) return json({ status: "interested", reason: null, note: null, updated_at: published });
      return answerInbox(request);
    });
    const tabs = await screen.findByRole("group", { name: messages.offers.filters });
    fireEvent.click(within(tabs).getByRole("button", { name: new RegExp(`^${messages.offers.archivedTab}`) }));
    const offer = await screen.findByRole("article");
    await within(offer).findByRole("heading", { name: "First offer" });

    fireEvent.click(within(offer).getByRole("button", { name: messages.trackingStatus.interested }));
    await waitFor(() => expect(sentRequests.some((sent) => new URL(sent.url).pathname.endsWith("/tracking"))).toBe(true));
    expect(within(screen.getByRole("article")).getByRole("heading", { name: "First offer" })).toBeTruthy();

    fireEvent.click(within(screen.getByRole("article")).getByRole("button", { name: messages.trackingStatus.applied }));
    expect(await screen.findByRole("heading", { name: "Second offer" })).toBeTruthy();
  });

  it("is a tab of its own, which asks for the archived offers of every status", async () => {
    renderInbox();
    const tabs = await screen.findByRole("group", { name: messages.offers.filters });
    fireEvent.click(within(tabs).getByRole("button", { name: new RegExp(`^${messages.offers.archivedTab}`) }));

    await waitFor(() => {
      const asked = sentRequests.map((sent) => new URL(sent.url)).filter((url) => url.pathname === "/offers" && url.searchParams.get("archived") === "true");
      expect(asked.at(-1)?.searchParams.getAll("tracking")).toEqual(["to_review", "interested", "applied", "dismissed"]);
    });
  });
});

describe("a long list", () => {
  // 60 offers to review, 50 a page; a decision takes an offer out of the list the API answers.
  function renderLongList() {
    let many = Array.from({ length: 60 }, (_, index) => ({ ...inboxOffer(`m${index}`, `Offer ${index}`, 90), is_new: false }));
    renderInbox(async (request) => {
      const url = new URL(request.url);
      if (url.pathname === "/offers") {
        const offset = Number(url.searchParams.get("offset") ?? 0);
        return json({
          offers: many.slice(offset, offset + 50),
          total: many.length,
          counts: { to_review: many.length, interested: 0, applied: 0, dismissed: 0, archived: 0 },
          filter_counts: { period: {}, work_mode: {}, country: [], contract: {}, pay: {}, source: [] },
        });
      }
      if (url.pathname.endsWith("/tracking")) {
        const offerId = url.pathname.split("/")[2];
        many = many.filter((one) => one.offer_id !== offerId);
        return json({ ...(await request.json()), updated_at: published });
      }
      const offer = many.find((one) => url.pathname === `/offers/${one.offer_id}`) ?? offers.find((one) => url.pathname === `/offers/${one.offer_id}`);
      if (offer) return json({ ...detailOf("o1"), offer: { ...detailOf("o1").offer, offer_id: offer.offer_id, title: offer.title }, summary: offer });
      return answerInbox(request);
    });
  }
  const rows = () => screen.getAllByRole("button", { name: /Offer \d+/ });

  it("shows 50 offers, then the next ones on demand, the focus on the first one it brings", async () => {
    renderLongList();
    const more = await screen.findByRole("button", { name: messages.offers.showMore(10) });
    expect(rows()).toHaveLength(50);
    fireEvent.click(more);

    await waitFor(() => expect(rows()).toHaveLength(60));
    expect(sentRequests.some((sent) => new URL(sent.url).searchParams.get("offset") === "50")).toBe(true);
    expect(screen.queryByRole("button", { name: /Show more|Show 1 more/ })).toBeNull();
    await waitFor(() => expect((document.activeElement as HTMLElement | null)?.dataset.offerId).toBe("m50"));
  });

  it("opens the next offer after a decision on the last one loaded, not the one above", async () => {
    renderLongList();
    await screen.findByRole("button", { name: messages.offers.showMore(10) });
    fireEvent.click(screen.getByRole("button", { name: /Offer 49(?!\d)/ }));
    const offer = await screen.findByRole("article");
    await within(offer).findByRole("heading", { name: "Offer 49" });

    fireEvent.click(within(offer).getByRole("button", { name: messages.trackingStatus.interested }));
    expect(await screen.findByRole("heading", { name: "Offer 50" })).toBeTruthy();
  });
});

describe("a fresh start", () => {
  const text = messages.freshStart;
  const settings = { daily_run_enabled: false, daily_run_time: "07:00:00", time_zone: "Europe/Paris", min_score_shown: 0 };

  function answerFresh(firstRun: boolean, lastRun: object | null = null) {
    return (request: Request): Response => {
      const path = new URL(request.url).pathname;
      if (path === "/stored-offers") return json({ counts: { to_review: 0, interested: 1, applied: 0, dismissed: 0, archived: 0 }, first_run: firstRun });
      if (path === "/settings") return json(settings);
      if (path === "/runs" && request.method === "POST") return json({ run_id: "r1", state: "running", started_at: published }, 202);
      if (path === "/last-run") return json(lastRun);
      return answerInbox(request);
    };
  }

  it("offers the days of the next run while no site was read, and starts it with them", async () => {
    renderInbox(answerFresh(true));
    const panel = await screen.findByRole("region", { name: text.title });
    // The panel's button starts the run: the banner leaves it its own.
    const banner = screen.getByRole("region", { name: messages.run.banner });
    expect(within(banner).queryByRole("button", { name: messages.run.start })).toBeNull();
    const days = within(panel).getByRole("slider", { name: messages.onboarding.firstRunDays });
    fireEvent.keyDown(days, { key: "ArrowRight" });
    fireEvent.keyDown(days, { key: "ArrowRight" });
    fireEvent.click(within(panel).getByRole("button", { name: text.start }));

    await expect.poll(() => sentRequests.some((request) => request.method === "POST")).toBe(true);
    const [start] = sentRequests.filter((request) => request.method === "POST");
    expect(await start.json()).toEqual({ lookback_days: 3 });
  });

  it("is not offered once a site was read", async () => {
    renderInbox(answerFresh(false));
    const banner = await screen.findByRole("region", { name: messages.run.banner });
    expect(await within(banner).findByRole("button", { name: messages.run.start })).toBeTruthy();
    expect(screen.queryByRole("region", { name: text.title })).toBeNull();
  });

  it("is not offered while a run goes", async () => {
    renderInbox(answerFresh(true, { run_id: "r1", state: "running", started_at: published, stage: "qualify_offer", stages: [] }));
    await screen.findByText(messages.run.running);
    expect(screen.queryByRole("region", { name: text.title })).toBeNull();
  });
});

describe("the search", () => {
  // The fake API keeps the offers whose title holds the words searched.
  function answerSearch(request: Request): Response | Promise<Response> {
    const url = new URL(request.url);
    const words = (url.searchParams.get("search") ?? "").toLowerCase();
    if (url.pathname !== "/offers" || !words) return answerInbox(request);
    const found = offers.filter((offer) => offer.title.toLowerCase().includes(words));
    return json({
      offers: found,
      total: found.length,
      counts: { to_review: found.length, interested: 0, applied: 0, dismissed: 0, archived: 0 },
      filter_counts: { period: {}, work_mode: {}, country: [], contract: {}, pay: {}, source: [] },
    });
  }
  const searched = () =>
    sentRequests.filter((request) => new URL(request.url).pathname === "/offers").map((request) => new URL(request.url).searchParams.get("search"));
  const text = messages.offers.search;

  it("opens a field under the toolbar, the button green, and the list follows each key", async () => {
    renderInbox(answerSearch);
    await screen.findByRole("button", { name: /First offer/ });
    const toggle = screen.getByRole("button", { name: text.button });
    expect(toggle.getAttribute("aria-expanded")).toBe("false");
    expect(screen.queryByRole("searchbox", { name: text.label })).toBeNull();

    fireEvent.click(toggle);
    expect(toggle.getAttribute("aria-expanded")).toBe("true");
    const field = screen.getByRole("searchbox", { name: text.label });
    expect(document.activeElement).toBe(field);
    expect(field.getAttribute("placeholder")).toBe(text.placeholder(messages.trackingStatus.to_review));

    fireEvent.change(field, { target: { value: "s" } });
    await waitFor(() => expect(searched()).toContain("s"));
    fireEvent.change(field, { target: { value: "sec " } });
    await waitFor(() => expect(searched()).toContain("sec"));
    await waitFor(() => expect(screen.queryByRole("button", { name: /First offer/ })).toBeNull());
    expect(screen.getByRole("button", { name: /Second offer/ })).toBeTruthy();
  });

  it("clears its search when the button closes it, so nothing stays hidden out of sight", async () => {
    renderInbox(answerSearch);
    await screen.findByRole("button", { name: /First offer/ });
    const toggle = screen.getByRole("button", { name: text.button });
    fireEvent.click(toggle);
    fireEvent.change(screen.getByRole("searchbox", { name: text.label }), { target: { value: "second" } });
    await waitFor(() => expect(screen.queryByRole("button", { name: /First offer/ })).toBeNull());

    fireEvent.click(toggle);
    expect(screen.queryByRole("searchbox", { name: text.label })).toBeNull();
    await screen.findByRole("button", { name: /First offer/ });
    expect(searched().at(-1)).toBeNull();
  });

  it("says when nothing matches, with a button that clears the search", async () => {
    renderInbox(answerSearch);
    await screen.findByRole("button", { name: /First offer/ });
    fireEvent.click(screen.getByRole("button", { name: text.button }));
    fireEvent.change(screen.getByRole("searchbox", { name: text.label }), { target: { value: "blockchain" } });
    await screen.findByText(text.empty("blockchain"));
    // The tab is not "All reviewed": the search found nothing in it.
    expect(screen.getByRole("heading", { level: 1 }).textContent).toBe(messages.pages.offers);
    // The field's ✕ and the button under the empty list both clear it: the latter has its words.
    const clearUnder = screen.getAllByRole("button", { name: text.clear }).find((button) => button.textContent === text.clear);
    fireEvent.click(clearUnder!);
    await screen.findByRole("button", { name: /First offer/ });
    expect((screen.getByRole("searchbox", { name: text.label }) as HTMLInputElement).value).toBe("");
  });

  it("clears on Escape, then closes and gives the focus back to the button", async () => {
    renderInbox(answerSearch);
    await screen.findByRole("button", { name: /First offer/ });
    const toggle = screen.getByRole("button", { name: text.button });
    fireEvent.click(toggle);
    const field = screen.getByRole("searchbox", { name: text.label });
    fireEvent.change(field, { target: { value: "second" } });
    fireEvent.keyDown(field, { key: "Escape" });
    expect((field as HTMLInputElement).value).toBe("");
    fireEvent.keyDown(field, { key: "Escape" });
    expect(screen.queryByRole("searchbox", { name: text.label })).toBeNull();
    expect(document.activeElement).toBe(toggle);
  });

  const address = () => screen.getByTestId("address").textContent ?? "";

  it("opens with the search of the address, its field open without taking the focus", async () => {
    renderInbox(answerSearch, ["/offers?search=second"]);
    await screen.findByRole("button", { name: /Second offer/ });
    expect(screen.queryByRole("button", { name: /First offer/ })).toBeNull();
    const field = screen.getByRole("searchbox", { name: text.label }) as HTMLInputElement;
    expect(field.value).toBe("second");
    expect(document.activeElement).not.toBe(field);
    expect(screen.getByRole("button", { name: text.button }).getAttribute("aria-expanded")).toBe("true");
    expect(searched()).toContain("second");
  });

  it("keeps its words through a change of tab, and replaces the address's entry at each key", async () => {
    renderInbox(answerSearch, ["/elsewhere", "/offers"]);
    await screen.findByRole("button", { name: /First offer/ });
    fireEvent.click(screen.getByRole("button", { name: text.button }));
    const field = screen.getByRole("searchbox", { name: text.label });
    fireEvent.change(field, { target: { value: "s" } });
    fireEvent.change(field, { target: { value: "se" } });
    await waitFor(() => expect(address()).toBe("/offers?search=se"));
    fireEvent.click(screen.getByRole("button", { name: new RegExp(messages.trackingStatus.interested) }));
    await waitFor(() => expect(address()).toBe("/offers?search=se&status=interested"));
    // Back: past the tab, then straight out of the page, no entry left per key typed.
    fireEvent.click(screen.getByRole("button", { name: "Browser back" }));
    await waitFor(() => expect(address()).toBe("/offers?search=se"));
    fireEvent.click(screen.getByRole("button", { name: "Browser back" }));
    await waitFor(() => expect(address()).toBe("/elsewhere"));
  });

  it("follows the address when it changes elsewhere: the menu's Offers, the browser's back", async () => {
    renderInbox(answerSearch, ["/offers?search=second", "/offers"]);
    await screen.findByRole("button", { name: /First offer/ });
    expect(screen.queryByRole("searchbox", { name: text.label })).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Browser back" }));
    const field = (await screen.findByRole("searchbox", { name: text.label })) as HTMLInputElement;
    expect(field.value).toBe("second");
    await waitFor(() => expect(screen.queryByRole("button", { name: /First offer/ })).toBeNull());

    fireEvent.click(screen.getByRole("link", { name: "Menu offers" }));
    await waitFor(() => expect(screen.queryByRole("searchbox", { name: text.label })).toBeNull());
    await screen.findByRole("button", { name: /First offer/ });
    expect(searched().at(-1)).toBeNull();
  });

  it("titles the page with its name when the filters empty the list, not \"All reviewed\"", async () => {
    renderInbox((request) => {
      const url = new URL(request.url);
      if (url.pathname !== "/offers" || !url.searchParams.has("work_mode")) return answerInbox(request);
      return json({
        offers: [],
        total: 0,
        counts: { to_review: 0, interested: 0, applied: 0, dismissed: 0, archived: 0 },
        filter_counts: { period: {}, work_mode: {}, country: [], contract: {}, pay: {}, source: [] },
      });
    }, ["/offers?mode=hybrid"]);
    await screen.findByText(messages.offers.emptyFiltered);
    expect(screen.getByRole("heading", { level: 1 }).textContent).toBe(messages.pages.offers);
  });
});
