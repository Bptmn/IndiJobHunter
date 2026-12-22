import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import type { ReactNode } from "react";
import { describe, expect, it } from "vitest";

import { TooltipProvider } from "@/components/ui/tooltip";
import { DemoUnavailableContext } from "@/lib/demo-unavailable";
import { messages } from "@/messages";
import { OfferDetail } from "@/pages/offers/offer-detail";
import { answerApi, json, sentRequests } from "@/test/fake-api";

const text = messages.offers.cv;
const published = new Date().toISOString();
const detail = {
  offer: {
    offer_id: "offer-1",
    run_id: "run-1",
    title: "Data engineer",
    published_at: published,
    sources: ["codeur"],
    urls_by_source: {},
    candidate: { candidate_id: "c-1", source: "codeur", title: "Data engineer", text: "An offer.", published_at: published, facts: {} },
    status: "qualified",
    score: { score: 72, criteria: [] },
  },
  summary: { offer_id: "offer-1", title: "Data engineer", score: 72, published_at: published, sources: ["codeur"], tracking: "to_review" },
  tracking: { status: "to_review", reason: null, note: null, updated_at: null },
  application_draft: null,
  tailored_cv: null,
};
const content = {
  headline: "Data engineer for pipelines",
  summary: "Builds data platforms.",
  positions: [
    { role: "Data engineer", company: "Acme", location: "Lyon", dates: "2023 – Present", highlights: ["Moved the warehouse to a lakehouse"] },
    { role: "Developer", company: "Contoso", location: "", dates: "2019 – 2021", highlights: [] },
  ],
  skills: ["dbt", "Airflow"],
  education: [],
  certifications: [],
  languages: ["English"],
};
let versions = 0;
const kept = (cvContent: object) => ({ content: cvContent, updated_at: new Date(Date.now() + ++versions * 1000).toISOString() });

function renderDetail(offer: object = detail, wrap: (children: ReactNode) => ReactNode = (children) => children) {
  let stored = offer;
  const keep = (cv: object | null, leftOut: object[] = []) => {
    stored = { ...stored, tailored_cv: cv };
    return json(cv && { cv, left_out: leftOut });
  };
  answerApi(async (request) => {
    const path = new URL(request.url).pathname;
    if (path === "/offers/offer-1") return json(stored);
    if (path === "/offers/offer-1/cv" && request.method === "POST") return keep(kept(content), [
        { kind: "highlight", text: "Ran the data team's rota" },
        { kind: "position", text: "Developer" },
      ]);
    if (path === "/offers/offer-1/cv" && request.method === "PUT") {
      const body = await request.json();
      return keep(body.content && kept(body.content));
    }
    if (path === "/me") return json({ version: "0.0.0", demo: false });
    return json([]);
  });
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={client}>
      <TooltipProvider>{wrap(<OfferDetail offerId="offer-1" onBack={() => {}} onDecided={() => {}} />)}</TooltipProvider>
    </QueryClientProvider>,
  );
}

const sent = (method: string) => sentRequests.filter((request) => request.method === method && new URL(request.url).pathname.endsWith("/cv"));

describe("the tailored CV", () => {
  it("has its tab in the application's window, is written on request with the note, then shows its page and what it left out", async () => {
    renderDetail();
    fireEvent.click(await screen.findByRole("button", { name: messages.offers.draft.start }));
    expect(screen.getByRole("tab", { name: messages.offers.draft.tabMessage }).getAttribute("aria-selected")).toBe("true");
    fireEvent.click(screen.getByRole("tab", { name: messages.offers.draft.tabCv }));
    expect(screen.getByRole("tab", { name: messages.offers.draft.tabCv }).getAttribute("aria-selected")).toBe("true");
    const shown = () => within(screen.getByRole("tabpanel"));
    fireEvent.change(shown().getByLabelText(messages.offers.draft.note), { target: { value: "My data work" } });
    // A switch of tab keeps the note.
    fireEvent.click(screen.getByRole("tab", { name: messages.offers.draft.tabMessage }));
    fireEvent.click(screen.getByRole("tab", { name: messages.offers.draft.tabCv }));
    expect((shown().getByLabelText(messages.offers.draft.note) as HTMLTextAreaElement).value).toBe("My data work");
    fireEvent.click(shown().getByRole("button", { name: text.write }));

    const page = (await screen.findByRole("img", { name: text.previewAlt })) as HTMLImageElement;
    expect(page.src).toContain("/api/offers/offer-1/cv.png?v=");
    expect(screen.getByText("Ran the data team's rota")).toBeTruthy();
    expect(screen.getByText(text.leftOutPosition("Developer"))).toBeTruthy();
    expect(await sent("POST")[0].clone().json()).toEqual({ note: "My data work" });
    const download = screen.getByRole("link", { name: text.download }) as HTMLAnchorElement;
    expect(download.getAttribute("href")).toContain("/api/offers/offer-1/cv.pdf?v=");
  });

  it("saves the user's changes, the PDF waiting for them", async () => {
    renderDetail({ ...detail, tailored_cv: kept(content) });
    fireEvent.click(await screen.findByRole("button", { name: messages.offers.draft.open }));
    // A CV kept with no message opens the window on it.
    expect(screen.getByRole("tab", { name: messages.offers.draft.tabCv }).getAttribute("aria-selected")).toBe("true");
    fireEvent.click(await screen.findByRole("radio", { name: text.edit }));
    fireEvent.change(screen.getByLabelText(text.headline), { target: { value: "Analytics engineer" } });
    expect(screen.getByText(text.unsaved)).toBeTruthy();
    expect(screen.queryByRole("link", { name: text.download })).toBeNull();

    // A position put on one line loses its lines and keeps its place.
    fireEvent.click(screen.getByRole("button", { name: text.toOneLine }));
    fireEvent.click(screen.getByRole("button", { name: text.save }));
    await waitFor(() => expect(sent("PUT")).toHaveLength(1));
    const { content: saved } = await sent("PUT")[0].clone().json();
    expect(saved.headline).toBe("Analytics engineer");
    expect(saved.positions.map((position: { role: string; highlights: string[] }) => [position.role, position.highlights])).toEqual([
      ["Data engineer", []],
      ["Developer", []],
    ]);
    expect(await screen.findByText(text.saved)).toBeTruthy();
    expect(screen.getByRole("link", { name: text.download })).toBeTruthy();
  });

  it("explains itself on a demo instead of calling the AI", async () => {
    let explained = "";
    renderDetail(detail, (children) => (
      <DemoUnavailableContext.Provider value={{ demo: true, explain: (what) => (explained = what) }}>{children}</DemoUnavailableContext.Provider>
    ));
    fireEvent.click(await screen.findByRole("button", { name: messages.offers.draft.start }));
    fireEvent.click(screen.getByRole("tab", { name: messages.offers.draft.tabCv }));
    fireEvent.click(within(screen.getByRole("tabpanel")).getByRole("button", { name: text.write }));
    expect(explained).toBe("tailoredCv");
    expect(sent("POST")).toHaveLength(0);
  });
});
