import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import type { ReactNode } from "react";
import { describe, expect, it, vi } from "vitest";

import { TooltipProvider } from "@/components/ui/tooltip";
import { DemoUnavailableContext } from "@/lib/demo-unavailable";
import { messages } from "@/messages";
import { ApplicationDraft } from "@/pages/offers/application-draft";
import { OfferDetail } from "@/pages/offers/offer-detail";
import { answerApi, json, sentRequests } from "@/test/fake-api";

const text = messages.offers.draft;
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
};
const written = { text: "Hello,\n\nSam", gaps: ["The offer asks for Airflow, which your profile does not state."], updated_at: published };

function renderDetail(offer: object = detail, wrap: (children: ReactNode) => ReactNode = (children) => children) {
  answerApi(async (request) => {
    const path = new URL(request.url).pathname;
    if (path === "/offers/offer-1") return json(offer);
    if (path === "/offers/offer-1/application-draft" && request.method === "POST") return json(written);
    if (path === "/offers/offer-1/application-draft" && request.method === "PUT") {
      const { text: kept } = await request.json();
      return json(kept.trim() ? { ...written, text: kept.trim() } : null);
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

const sent = (method: string) => sentRequests.filter((request) => request.method === method && new URL(request.url).pathname.endsWith("/application-draft"));

describe("the application draft", () => {
  it("is written on request with the note, then shown with what the profile does not say", async () => {
    renderDetail();
    fireEvent.change(await screen.findByLabelText(text.note), { target: { value: "Keep it short" } });
    fireEvent.click(screen.getByRole("button", { name: text.write }));

    expect(((await screen.findByLabelText(text.text)) as HTMLTextAreaElement).value).toBe(written.text);
    expect(screen.getByText(written.gaps[0])).toBeTruthy();
    expect(await sent("POST")[0].clone().json()).toEqual({ note: "Keep it short" });
  });

  it("asks before a new draft replaces the one kept", async () => {
    renderDetail({ ...detail, application_draft: written });
    fireEvent.click(await screen.findByRole("button", { name: text.writeAgain }));
    expect(screen.getByText(text.replace)).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: text.replaceCancel }));
    expect(sent("POST")).toHaveLength(0);

    fireEvent.click(screen.getByRole("button", { name: text.writeAgain }));
    fireEvent.click(screen.getByRole("button", { name: text.replaceConfirm }));
    await waitFor(() => expect(sent("POST")).toHaveLength(1));
  });

  it("shows a draft that changed under the field, unless the user is changing it", () => {
    const client = new QueryClient();
    const show = (draft: typeof written) => (
      <QueryClientProvider client={client}>
        <ApplicationDraft offerId="offer-1" draft={draft} />
      </QueryClientProvider>
    );
    // A draft written after the user left the offer and came back reaches a field opened before it.
    const { rerender } = render(show(written));
    rerender(show({ ...written, text: "A new draft" }));
    const field = screen.getByLabelText(text.text) as HTMLTextAreaElement;
    expect(field.value).toBe("A new draft");

    fireEvent.change(field, { target: { value: "My own words" } });
    rerender(show({ ...written, text: "Another draft" }));
    expect(field.value).toBe("My own words");
  });

  it("saves the user's changes with its button, and a blank text forgets it", async () => {
    renderDetail({ ...detail, application_draft: written });
    const field = (await screen.findByLabelText(text.text)) as HTMLTextAreaElement;
    fireEvent.change(field, { target: { value: "My own words " } });
    fireEvent.click(screen.getByRole("button", { name: messages.form.saveField(text.text) }));
    await waitFor(() => expect(field.value).toBe("My own words"));
    expect(await sent("PUT")[0].clone().json()).toEqual({ text: "My own words " });

    fireEvent.change(field, { target: { value: "" } });
    fireEvent.click(screen.getByRole("button", { name: messages.form.saveField(text.text) }));
    await waitFor(() => expect(screen.queryByLabelText(text.text)).toBeNull());
    expect(screen.getByRole("button", { name: text.write })).toBeTruthy();
  });

  it("on a demo, explains at once, even with a draft kept", async () => {
    const explain = vi.fn();
    renderDetail({ ...detail, application_draft: written }, (children) => <DemoUnavailableContext.Provider value={{ demo: true, explain }}>{children}</DemoUnavailableContext.Provider>);
    fireEvent.click(await screen.findByRole("button", { name: text.writeAgain }));
    expect(explain).toHaveBeenCalledWith("applicationDraft");
    expect(screen.queryByText(text.replace)).toBeNull();
  });

  it("on a demo, explains instead of asking the AI", async () => {
    const explain = vi.fn();
    renderDetail(detail, (children) => <DemoUnavailableContext.Provider value={{ demo: true, explain }}>{children}</DemoUnavailableContext.Provider>);
    fireEvent.click(await screen.findByRole("button", { name: text.write }));
    expect(explain).toHaveBeenCalledWith("applicationDraft");
    expect(sent("POST")).toHaveLength(0);
  });
});
