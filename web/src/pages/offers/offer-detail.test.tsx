import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import type { ReactNode } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { TooltipProvider } from "@/components/ui/tooltip";
import { en as messages } from "@/i18n/en";
import { OfferDetail } from "@/pages/offers/offer-detail";
import { answerApi, json, sentRequests } from "@/test/fake-api";

const published = new Date().toISOString();
const summary = {
  offer_id: "offer-1",
  title: "AI engineer",
  score: 72,
  published_at: published,
  sources: ["codeur"],
  client: null,
  daily_rate_min: 450,
  daily_rate_max: 450,
  budget_min: null,
  budget_max: null,
  duration: null,
  remote_policy: "full_remote",
  tracking: "to_review",
};
const detail = {
  offer: {
    offer_id: "offer-1",
    run_id: "run-1",
    title: "AI engineer",
    published_at: published,
    sources: ["codeur"],
    urls_by_source: {},
    candidate: { candidate_id: "c-1", source: "codeur", title: "AI engineer", text: "An offer.", published_at: published, facts: {} },
    status: "qualified",
    score: { score: 72, criteria: [] },
  },
  summary,
  tracking: { status: "to_review", reason: null, note: null, updated_at: null },
};
const logo = "data:image/svg+xml;base64,PHN2Zy8+";
const sources = ["codeur", "collective", "free_work"].map((name) => ({ name, display_name: name, logo, logo_on_dark: null }));

function renderWithApi(children: ReactNode, offer: object = detail, demo = false) {
  answerApi(async (request) => {
    const path = new URL(request.url).pathname;
    if (path === "/offers/offer-1") return json(offer);
    if (path === "/me") return json({ version: "0.0.0", demo });
    if (path === "/sources") return json(sources);
    if (path.endsWith("/tracking")) return json({ ...(await request.json()), updated_at: published });
    if (path.endsWith("/archived")) {
      const { archived } = await request.json();
      return json({ status: "applied", reason: null, note: null, updated_at: published, archived_at: archived ? published : null });
    }
    return json([]);
  });
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={client}>
      <TooltipProvider>{children}</TooltipProvider>
    </QueryClientProvider>,
  );
}

async function sentBody(path: string): Promise<unknown> {
  const request = sentRequests.find((sent) => sent.method === "PUT" && new URL(sent.url).pathname === path);
  return request ? request.clone().json() : undefined;
}

describe("dismissing an offer", () => {
  it("asks why first, then saves the reason chosen", async () => {
    const decided = vi.fn();
    renderWithApi(<OfferDetail offerId="offer-1" onBack={() => {}} onDecided={decided} />);

    fireEvent.click(await screen.findByRole("button", { name: messages.trackingStatus.dismissed }));
    expect(screen.getByText(messages.offers.dismissWhy)).toBeTruthy();
    expect(sentRequests.some((sent) => sent.method === "PUT")).toBe(false);

    fireEvent.click(screen.getByRole("button", { name: messages.dismissalReason.rate }));
    await waitFor(() => expect(decided).toHaveBeenCalledWith("dismissed"));
    expect(await sentBody("/offers/offer-1/tracking")).toEqual({ status: "dismissed", reason: "rate", note: null });
  });

  it("can go without a reason", async () => {
    const decided = vi.fn();
    renderWithApi(<OfferDetail offerId="offer-1" onBack={() => {}} onDecided={decided} />);

    fireEvent.click(await screen.findByRole("button", { name: messages.trackingStatus.dismissed }));
    fireEvent.click(screen.getByRole("button", { name: messages.offers.dismissWithoutReason }));
    await waitFor(() => expect(decided).toHaveBeenCalledWith("dismissed"));
    expect(await sentBody("/offers/offer-1/tracking")).toEqual({ status: "dismissed", reason: null, note: null });
  });
});

describe("on a phone", () => {
  const phone = () => vi.stubGlobal("matchMedia", (query: string) => ({ matches: true, media: query, addEventListener() {}, removeEventListener() {} }));
  afterEach(() => vi.unstubAllGlobals());

  it("changes the status from the triage bar, and asks why in a sheet", async () => {
    phone();
    const decided = vi.fn();
    renderWithApi(<OfferDetail offerId="offer-1" onBack={() => {}} onDecided={decided} />);

    const bar = await screen.findByRole("group", { name: messages.trackingStatus.label });
    expect(within(bar).getAllByRole("button").map((button) => button.textContent)).toEqual([
      messages.trackingStatus.dismissed,
      messages.trackingStatus.applied,
      messages.trackingStatus.interested,
    ]);
    fireEvent.click(within(bar).getByRole("button", { name: messages.trackingStatus.dismissed }));
    const sheet = screen.getByRole("dialog", { name: messages.offers.dismissWhy });
    fireEvent.click(within(sheet).getByRole("button", { name: messages.dismissalReason.stack }));
    await waitFor(() => expect(decided).toHaveBeenCalledWith("dismissed"));
    expect(await sentBody("/offers/offer-1/tracking")).toEqual({ status: "dismissed", reason: "stack", note: null });
  });

  it("puts To review in the place of the offer's status", async () => {
    phone();
    renderWithApi(<OfferDetail offerId="offer-1" onBack={() => {}} onDecided={() => {}} />, {
      ...detail,
      tracking: { ...detail.tracking, status: "interested" },
    });

    const bar = await screen.findByRole("group", { name: messages.trackingStatus.label });
    expect(within(bar).getAllByRole("button").map((button) => button.textContent)).toEqual([
      messages.trackingStatus.dismissed,
      messages.trackingStatus.applied,
      messages.trackingStatus.to_review,
    ]);
  });

  it("changes a dismissed offer's reason from its banner, in the same sheet", async () => {
    phone();
    const decided = vi.fn();
    renderWithApi(<OfferDetail offerId="offer-1" onBack={() => {}} onDecided={decided} />, {
      ...detail,
      tracking: { ...detail.tracking, status: "dismissed", reason: "rate" },
    });

    fireEvent.click(await screen.findByRole("button", { name: `${messages.facts.labels.dismissalReason}: ${messages.dismissalReason.rate}${messages.offers.changeReason}` }));
    const sheet = screen.getByRole("dialog", { name: messages.offers.dismissedWhy });
    expect(within(sheet).getByRole("button", { name: messages.dismissalReason.rate }).getAttribute("aria-pressed")).toBe("true");
    fireEvent.click(within(sheet).getByRole("button", { name: messages.dismissalReason.stack }));
    await waitFor(() => expect(decided).toHaveBeenCalledWith("dismissed"));
    expect(await sentBody("/offers/offer-1/tracking")).toEqual({ status: "dismissed", reason: "stack", note: null });
  });
});

describe("a dismissed offer without a reason, on a phone", () => {
  afterEach(() => vi.unstubAllGlobals());

  it("offers to add one", async () => {
    vi.stubGlobal("matchMedia", (query: string) => ({ matches: true, media: query, addEventListener() {}, removeEventListener() {} }));
    renderWithApi(<OfferDetail offerId="offer-1" onBack={() => {}} onDecided={() => {}} />, {
      ...detail,
      tracking: { ...detail.tracking, status: "dismissed" },
    });

    fireEvent.click(await screen.findByRole("button", { name: messages.offers.addReason }));
    expect(screen.getByRole("dialog", { name: messages.offers.dismissedWhy })).toBeTruthy();
  });
});

describe("the duration", () => {
  it("shows the offer's own words", async () => {
    renderWithApi(<OfferDetail offerId="offer-1" onBack={() => {}} onDecided={() => {}} />, {
      ...detail,
      summary: { ...summary, duration: "1 to 3 months", mission_duration: "intermediate" },
    });

    expect(await screen.findByText("1 to 3 months")).toBeTruthy();
    expect(screen.queryByText(messages.offers.durations.intermediate)).toBeNull();
  });
});

describe("the score's detail", () => {
  const scored = { ...detail, offer: { ...detail.offer, score: { score: 72, criteria: [{ criterion_id: "work_fit", weight: 1, rating: 8, explanation: "Work you look for." }] } } };

  it("is folded on an install of one's own", async () => {
    renderWithApi(<OfferDetail offerId="offer-1" onBack={() => {}} onDecided={() => {}} />, scored);
    const summaryLine = await screen.findByText(messages.offers.scoreDetail);
    expect(summaryLine.closest("details")?.open).toBe(false);
  });

  it("is open on a demo, where a visitor came to see how an offer is scored", async () => {
    renderWithApi(<OfferDetail offerId="offer-1" onBack={() => {}} onDecided={() => {}} />, scored, true);
    const summaryLine = await screen.findByText(messages.offers.scoreDetail);
    await waitFor(() => expect(summaryLine.closest("details")?.open).toBe(true));
  });
});

describe("a fixed price's estimated work", () => {
  const fixedPrice = { ...summary, daily_rate_min: null, daily_rate_max: null, budget_min: 3000, budget_max: 3000, budget_currency: "USD" };

  it("shows the days, what the price pays a day over the fewest, and what was counted", async () => {
    const effort = { counted: "A chatbot (4 to 7 days) and an admin page (1 to 3 days).", effort_days_min: 5, effort_days_max: 10 };
    renderWithApi(<OfferDetail offerId="offer-1" onBack={() => {}} onDecided={() => {}} />, {
      ...detail,
      offer: { ...detail.offer, effort },
      summary: fixedPrice,
    });

    expect(await screen.findByText("5–10 days of work, ≈ 600 $/day")).toBeTruthy();
    expect(screen.getByText(effort.counted)).toBeTruthy();
  });

  it("says when the work could not be counted, and why", async () => {
    const effort = { counted: "The offer asks for ongoing support.", effort_days_min: null, effort_days_max: null };
    renderWithApi(<OfferDetail offerId="offer-1" onBack={() => {}} onDecided={() => {}} />, {
      ...detail,
      offer: { ...detail.offer, effort },
      summary: fixedPrice,
    });

    expect(await screen.findByText(messages.facts.effortNotCounted)).toBeTruthy();
    expect(screen.getByText(effort.counted)).toBeTruthy();
  });

  it("shows nothing for an offer with no estimate", async () => {
    renderWithApi(<OfferDetail offerId="offer-1" onBack={() => {}} onDecided={() => {}} />);

    expect(await screen.findByText("450 €/day")).toBeTruthy();
    expect(screen.queryByText(messages.facts.effortNotCounted)).toBeNull();
  });
});

describe("the note", () => {
  it("goes with the reason when typed while dismissing", async () => {
    const decided = vi.fn();
    renderWithApi(<OfferDetail offerId="offer-1" onBack={() => {}} onDecided={decided} />);

    fireEvent.click(await screen.findByRole("button", { name: messages.trackingStatus.dismissed }));
    const group = screen.getByRole("group", { name: messages.offers.dismissWhy });
    fireEvent.change(within(group).getByRole("textbox", { name: messages.offers.note }), {
      target: { value: "Ten years of experience asked" },
    });
    fireEvent.click(screen.getByRole("button", { name: messages.dismissalReason.seniority }));
    await waitFor(() => expect(decided).toHaveBeenCalledWith("dismissed"));
    expect(await sentBody("/offers/offer-1/tracking")).toEqual({
      status: "dismissed",
      reason: "seniority",
      note: "Ten years of experience asked",
    });
  });

  it("saves with its button once changed, then says it is saved", async () => {
    renderWithApi(<OfferDetail offerId="offer-1" onBack={() => {}} onDecided={() => {}} />);

    const note = await screen.findByRole("textbox", { name: messages.offers.note });
    expect(screen.queryByRole("button", { name: messages.form.saveField(messages.offers.note) })).toBeNull();
    fireEvent.change(note, { target: { value: "Call the recruiter" } });
    fireEvent.blur(note);
    expect(sentRequests.some((sent) => sent.method === "PUT")).toBe(false);

    fireEvent.click(screen.getByRole("button", { name: messages.form.saveField(messages.offers.note) }));
    expect(await screen.findByText(messages.form.saved)).toBeTruthy();
    expect(await sentBody("/offers/offer-1/tracking")).toEqual({ status: "to_review", reason: null, note: "Call the recruiter" });
    expect(screen.queryByRole("button", { name: messages.form.saveField(messages.offers.note) })).toBeNull();
  });

  it("says under itself only that it could not be saved, not under the status", async () => {
    answerApi((request) => {
      const path = new URL(request.url).pathname;
      if (path.endsWith("/tracking")) return json({ detail: "down" }, 500);
      if (path === "/offers/offer-1") return json(detail);
      return json([]);
    });
    const client = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } });
    render(
      <QueryClientProvider client={client}>
        <TooltipProvider>
          <OfferDetail offerId="offer-1" onBack={() => {}} onDecided={() => {}} />
        </TooltipProvider>
      </QueryClientProvider>,
    );

    fireEvent.change(await screen.findByRole("textbox", { name: messages.offers.note }), { target: { value: "Call the recruiter" } });
    fireEvent.click(screen.getByRole("button", { name: messages.form.saveField(messages.offers.note) }));
    expect(await screen.findByText(messages.form.saveFailed)).toBeTruthy();
    expect(screen.queryByText(messages.offers.saveFailed)).toBeNull();
  });

  it("keeps the status of a decision still on its way when saved after it", async () => {
    // The decision's answer waits until the test lets it go; every other answer comes at once.
    let answerDecision = () => {};
    const decisionAnswered = new Promise<void>((resolve) => (answerDecision = resolve));
    answerApi(async (request) => {
      const path = new URL(request.url).pathname;
      if (path === "/offers/offer-1") return json(detail);
      if (path.endsWith("/tracking")) {
        const body = await request.json();
        if (body.status === "interested" && body.note === "Call the recruiter") await decisionAnswered;
        return json({ ...body, updated_at: published });
      }
      return json([]);
    });
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(
      <QueryClientProvider client={client}>
        <TooltipProvider>
          <OfferDetail offerId="offer-1" onBack={() => {}} onDecided={() => {}} />
        </TooltipProvider>
      </QueryClientProvider>,
    );

    fireEvent.change(await screen.findByRole("textbox", { name: messages.offers.note }), { target: { value: "Call the recruiter" } });
    fireEvent.click(screen.getByRole("button", { name: messages.trackingStatus.interested }));
    // Save still shows under the note while the decision, which sends it, is on its way.
    fireEvent.click(screen.getByRole("button", { name: messages.form.saveField(messages.offers.note) }));
    answerDecision();

    await waitFor(() => expect(sentRequests.filter((sent) => sent.method === "PUT")).toHaveLength(2));
    const [, noteSave] = sentRequests.filter((sent) => sent.method === "PUT");
    expect(await noteSave!.clone().json()).toEqual({ status: "interested", reason: null, note: "Call the recruiter" });
  });

  it("goes back to the saved note on Cancel", async () => {
    renderWithApi(<OfferDetail offerId="offer-1" onBack={() => {}} onDecided={() => {}} />);

    const note = await screen.findByRole("textbox", { name: messages.offers.note });
    fireEvent.change(note, { target: { value: "Draft" } });
    fireEvent.click(screen.getByRole("button", { name: messages.form.cancelField(messages.offers.note) }));
    expect((note as HTMLTextAreaElement).value).toBe("");
    expect(sentRequests.some((sent) => sent.method === "PUT")).toBe(false);
  });
});

describe("the offer's links", () => {
  it("links each source's logo to its listing, and shows one button per site", async () => {
    const own = "https://www.free-work.com/fr/tech-it/job-mission/dev/agentic-ai";
    const copy = `${own}?utm_source=indeed`;
    const offer = {
      ...detail,
      offer: { ...detail.offer, sources: ["free_work", "collective", "codeur"], urls_by_source: { free_work: own, collective: copy } },
    };
    renderWithApi(<OfferDetail offerId="offer-1" onBack={() => {}} onDecided={() => {}} />, offer);

    // Both logos open Free-Work, where each source lists it, then one button for the site; Codeur
    // gives no address, so its logo is no link.
    const links = await screen.findAllByRole("link", { name: messages.offers.openOn("free-work.com") });
    expect(links.map((link) => link.getAttribute("href"))).toEqual([own, copy, own]);
    expect(screen.getAllByRole("link")).toHaveLength(3);
  });
});

describe("a decision that could not be saved", () => {
  it("says so on its offer, not on the next one", async () => {
    answerApi((request) => {
      const path = new URL(request.url).pathname;
      if (path.endsWith("/tracking")) return json({ detail: "down" }, 500);
      if (path === "/offers/offer-2") return json({ ...detail, offer: { ...detail.offer, offer_id: "offer-2", title: "Data engineer" } });
      if (path === "/offers/offer-1") return json(detail);
      return json([]);
    });
    const client = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } });
    const shown = (offerId: string) => (
      <QueryClientProvider client={client}>
        <TooltipProvider>
          <OfferDetail offerId={offerId} onBack={() => {}} onDecided={() => {}} />
        </TooltipProvider>
      </QueryClientProvider>
    );
    const { rerender } = render(shown("offer-1"));

    fireEvent.click(await screen.findByRole("button", { name: messages.trackingStatus.interested }));
    expect(await screen.findByText(messages.offers.saveFailed)).toBeTruthy();

    rerender(shown("offer-2"));
    await screen.findByRole("heading", { name: "Data engineer" });
    expect(screen.queryByText(messages.offers.saveFailed)).toBeNull();
  });
});

describe("the archive", () => {
  it("archives an offer the user applied to, then puts it back with the applications", async () => {
    const onArchived = vi.fn();
    const applied = { ...detail, tracking: { ...detail.tracking, status: "applied", archived_at: null } };
    renderWithApi(<OfferDetail offerId="offer-1" onBack={() => {}} onDecided={() => {}} onArchived={onArchived} />, applied);

    fireEvent.click(await screen.findByRole("button", { name: messages.offers.archive }));
    expect(await screen.findByText(messages.offers.archived)).toBeTruthy();
    expect(await sentBody("/offers/offer-1/archived")).toEqual({ archived: true });
    await waitFor(() => expect(onArchived).toHaveBeenCalledTimes(1));
    expect(screen.getByRole("button", { name: messages.offers.unarchive })).toBeTruthy();
  });

  it("reads the offer again when its status stops being Applied, as the archive's rule changes", async () => {
    const archivedApplication = { ...detail, summary: { ...summary, archived: true }, tracking: { ...detail.tracking, status: "applied", archived_at: published } };
    renderWithApi(<OfferDetail offerId="offer-1" onBack={() => {}} onDecided={() => {}} />, archivedApplication);
    const reads = () => sentRequests.filter((sent) => sent.method === "GET" && new URL(sent.url).pathname === "/offers/offer-1");
    fireEvent.click(await screen.findByRole("button", { name: messages.trackingStatus.interested }));

    await waitFor(() => expect(reads()).toHaveLength(2));
  });

  it("says an offer archived on its own is archived, with nothing to archive by hand", async () => {
    const old = { ...detail, summary: { ...summary, archived: true } };
    renderWithApi(<OfferDetail offerId="offer-1" onBack={() => {}} onDecided={() => {}} />, old);

    expect(await screen.findByText(messages.offers.archived)).toBeTruthy();
    expect(screen.queryByRole("button", { name: messages.offers.archive })).toBeNull();
  });
});

describe("a monthly pay", () => {
  it("shows what it pays a day, in place of the fixed price its source listed", async () => {
    const monthly = {
      ...summary,
      daily_rate_min: null,
      daily_rate_max: null,
      monthly_pay_min: 2500,
      monthly_pay_max: 2500,
      monthly_pay_currency: "USD",
      monthly_pay_per_day_min: 125,
      monthly_pay_per_day_max: 125,
    };
    renderWithApi(<OfferDetail offerId="offer-1" onBack={() => {}} onDecided={() => {}} />, { ...detail, summary: monthly });

    expect(await screen.findByText("2,500 $/month, ≈ 125 $/day")).toBeTruthy();
    expect(screen.getByText(messages.facts.labels.monthlyPay, { exact: false })).toBeTruthy();
  });
});
