import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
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
const written = { text: "Hello,\n\nI built **a triage agent**.\n\nSam", gaps: ["The offer asks for Airflow, which your profile does not state."], updated_at: published };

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

// Tiptap puts its editor on the editable element: the tests change the text through it, as the
// browser's typing is not something jsdom carries to ProseMirror.
type EditorElement = HTMLElement & { editor: import("@tiptap/core").Editor };
const draftEditor = async () => (await screen.findByRole("textbox", { name: text.text })) as EditorElement;
const openWindow = async (name: string = text.start) => fireEvent.click(await screen.findByRole("button", { name }));

describe("the application draft", () => {
  it("opens in a window, is written on request with the note, then shown formatted with its gaps", async () => {
    renderDetail();
    await openWindow();
    fireEvent.change(await screen.findByLabelText(text.note), { target: { value: "Keep it short" } });
    fireEvent.click(screen.getByRole("button", { name: text.write }));

    const editor = await draftEditor();
    await waitFor(() => expect(editor.querySelector("strong")?.textContent).toBe("a triage agent"));
    expect(screen.getByText(written.gaps[0])).toBeTruthy();
    expect(await sent("POST")[0].clone().json()).toEqual({ note: "Keep it short" });
  });

  it("asks before a new draft replaces the one kept", async () => {
    renderDetail({ ...detail, application_draft: written });
    await openWindow(text.open);
    fireEvent.click(await screen.findByRole("button", { name: text.writeAgain }));
    expect(screen.getByText(text.replace)).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: text.replaceCancel }));
    expect(sent("POST")).toHaveLength(0);

    fireEvent.click(screen.getByRole("button", { name: text.writeAgain }));
    fireEvent.click(screen.getByRole("button", { name: text.replaceConfirm }));
    await waitFor(() => expect(sent("POST")).toHaveLength(1));
  });

  it("saves the user's changes as Markdown, and a blank text forgets it", async () => {
    renderDetail({ ...detail, application_draft: written });
    await openWindow(text.open);
    const editor = await draftEditor();
    const save = screen.getByRole("button", { name: text.save }) as HTMLButtonElement;
    expect(save.disabled).toBe(true);

    act(() => editor.editor.commands.setContent("My **own** words\n\n- one\n- two", { contentType: "markdown" }));
    expect(screen.getByText(text.unsaved)).toBeTruthy();
    fireEvent.click(save);
    await waitFor(() => expect(sent("PUT")).toHaveLength(1));
    expect(await sent("PUT")[0].clone().json()).toEqual({ text: "My **own** words\n\n- one\n- two" });
    await waitFor(() => expect(screen.getByText(text.saved)).toBeTruthy());

    act(() => editor.editor.commands.clearContent(true));
    fireEvent.click(screen.getByRole("button", { name: text.save }));
    await waitFor(() => expect(screen.queryByRole("textbox", { name: text.text })).toBeNull());
    expect(screen.getByRole("button", { name: text.write })).toBeTruthy();
  });

  it("keeps the changes not saved when the window is closed and opened again", async () => {
    renderDetail({ ...detail, application_draft: written });
    await openWindow(text.open);
    act(() => (screen.getByRole("textbox", { name: text.text }) as EditorElement).editor.commands.setContent("Changed", { contentType: "markdown" }));
    fireEvent.click(screen.getByRole("button", { name: messages.ui.close }));
    await waitFor(() => expect(screen.queryByRole("textbox", { name: text.text })).toBeNull());

    await openWindow(text.open);
    expect((await draftEditor()).textContent).toBe("Changed");
    expect(screen.getByText(text.unsaved)).toBeTruthy();
  });

  it("shows a draft that changed under the editor, unless the user is changing it", async () => {
    const client = new QueryClient();
    const show = (draft: typeof written) => (
      <QueryClientProvider client={client}>
        <ApplicationDraft offerId="offer-1" offerTitle="Data engineer" draft={draft} />
      </QueryClientProvider>
    );
    // A draft written after the window was closed and opened again reaches an editor opened before it.
    const { rerender } = render(show(written));
    await openWindow(text.open);
    rerender(show({ ...written, text: "A new draft" }));
    const editor = await draftEditor();
    await waitFor(() => expect(editor.textContent).toBe("A new draft"));

    act(() => editor.editor.commands.setContent("My own words", { contentType: "markdown" }));
    rerender(show({ ...written, text: "Another draft" }));
    expect(editor.textContent).toBe("My own words");
  });

  it("on a demo, explains at once, even with a draft kept", async () => {
    const explain = vi.fn();
    renderDetail({ ...detail, application_draft: written }, (children) => <DemoUnavailableContext.Provider value={{ demo: true, explain }}>{children}</DemoUnavailableContext.Provider>);
    await openWindow(text.open);
    fireEvent.click(await screen.findByRole("button", { name: text.writeAgain }));
    expect(explain).toHaveBeenCalledWith("applicationDraft");
    expect(screen.queryByText(text.replace)).toBeNull();
  });

  it("on a demo, explains instead of asking the AI", async () => {
    const explain = vi.fn();
    renderDetail(detail, (children) => <DemoUnavailableContext.Provider value={{ demo: true, explain }}>{children}</DemoUnavailableContext.Provider>);
    await openWindow();
    fireEvent.click(await screen.findByRole("button", { name: text.write }));
    expect(explain).toHaveBeenCalledWith("applicationDraft");
    expect(sent("POST")).toHaveLength(0);
  });
});
