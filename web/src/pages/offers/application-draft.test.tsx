import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import type { ReactNode } from "react";
import { describe, expect, it, vi } from "vitest";

import { TooltipProvider } from "@/components/ui/tooltip";
import { DemoUnavailableContext } from "@/lib/demo-unavailable";
import { messages } from "@/messages";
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
// As the AI writes it: a line break as a single newline, and characters the editor writes back
// escaped (`&`, `_`), which no change of the user's makes.
const written = {
  text: "Hello,\n\nI built **a triage agent** for R&D, in snake_case.\n\nBest regards,\nSam",
  gaps: ["The offer asks for Airflow, which your profile does not state."],
  answers: [],
  updated_at: published,
};

// Each draft written or saved is a new one, as the API dates it.
let drafts = 0;
const newDraft = (draftText: string) => ({ ...written, text: draftText, updated_at: new Date(Date.now() + ++drafts * 1000).toISOString() });

function renderDetail(
  offer: object = detail,
  wrap: (children: ReactNode) => ReactNode = (children) => children,
  writing: Promise<void> = Promise.resolve(),
) {
  // The API keeps the last draft written or saved, which the offer's detail then answers.
  let stored = offer;
  const keep = (draft: object | null) => {
    stored = { ...stored, application_draft: draft };
    return json(draft);
  };
  answerApi(async (request) => {
    const path = new URL(request.url).pathname;
    if (path === "/offers/offer-1") return json(stored);
    if (path === "/offers/offer-1/application-draft" && request.method === "POST") {
      await writing;
      return keep(newDraft("A new draft"));
    }
    if (path === "/offers/offer-1/application-draft" && request.method === "PUT") {
      const { text: kept } = await request.json();
      return keep(kept.trim() ? newDraft(kept.trim()) : null);
    }
    if (path === "/offers/offer-1/tracking" && request.method === "PUT") {
      const tracking = { ...(await request.json()), updated_at: published, archived_at: null };
      stored = { ...stored, tracking };
      return json(tracking);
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
    fireEvent.change(await within(await screen.findByRole("tabpanel")).findByLabelText(text.note), { target: { value: "Keep it short" } });
    fireEvent.click(screen.getByRole("button", { name: text.write }));

    const editor = await draftEditor();
    await waitFor(() => expect(editor.textContent).toBe("A new draft"));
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
    expect(editor.querySelector("strong")?.textContent).toBe("a triage agent");
    expect(editor.querySelector("br")).toBeTruthy();
    // The draft as the AI wrote it is no change of the user's, though the editor writes it otherwise.
    const save = screen.getByRole("button", { name: text.save }) as HTMLButtonElement;
    expect(save.disabled).toBe(true);
    expect(screen.queryByText(text.unsaved)).toBeNull();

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

  it("shows a new draft written while the window was closed, in place of the changes it replaced", async () => {
    let finish = () => {};
    renderDetail({ ...detail, application_draft: written }, undefined, new Promise((resolve) => (finish = resolve)));
    await openWindow(text.open);
    act(() => (screen.getByRole("textbox", { name: text.text }) as EditorElement).editor.commands.setContent("My own words", { contentType: "markdown" }));
    fireEvent.click(screen.getByRole("button", { name: text.writeAgain }));
    fireEvent.click(screen.getByRole("button", { name: text.replaceConfirm }));
    await waitFor(() => expect(screen.getByRole("button", { name: text.writing })).toBeTruthy());
    fireEvent.click(screen.getByRole("button", { name: messages.ui.close }));
    await waitFor(() => expect(screen.queryByRole("textbox", { name: text.text })).toBeNull());

    // Opened again while the AI writes, the window shows the changes, then the new draft once written.
    await openWindow(text.open);
    expect((await draftEditor()).textContent).toBe("My own words");
    act(() => finish());
    await waitFor(async () => expect((await draftEditor()).textContent).toBe("A new draft"));
    expect(screen.queryByText(text.unsaved)).toBeNull();

    // Closed and opened again, it still shows the new draft, not the changes it replaced.
    fireEvent.click(screen.getByRole("button", { name: messages.ui.close }));
    await waitFor(() => expect(screen.queryByRole("textbox", { name: text.text })).toBeNull());
    await openWindow(text.open);
    expect((await draftEditor()).textContent).toBe("A new draft");
  });

  it("refuses to save a draft longer than the API keeps, and says by how much", async () => {
    renderDetail({ ...detail, application_draft: written });
    await openWindow(text.open);
    const editor = await draftEditor();
    act(() => editor.editor.commands.setContent("a".repeat(5010), { contentType: "markdown" }));
    expect(screen.getByText(text.tooLong(10))).toBeTruthy();
    expect((screen.getByRole("button", { name: text.save }) as HTMLButtonElement).disabled).toBe(true);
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

  it("shows the answers to the site's questions, each copied on its own, and leaves the others to the user", async () => {
    const writeText = vi.fn(() => Promise.resolve());
    Object.defineProperty(navigator, "clipboard", { value: { writeText }, configurable: true });
    const answers = [
      { question: "Available within a month?", choices: ["Yes", "No"], answer: "Yes" },
      { question: "Describe an agent you built.", choices: [], answer: "A triage agent." },
      { question: "Do you agree with the rate?", choices: ["Yes", "No"], answer: "" },
    ];
    const questions = answers.map(({ question, choices }) => ({ text: question, choices }));
    const candidate = { ...detail.offer.candidate, facts: { application_questions: questions } };
    renderDetail({ ...detail, offer: { ...detail.offer, candidate }, application_draft: { ...written, answers } });
    await openWindow(text.open);

    expect(screen.getByText(text.readsQuestions(3))).toBeTruthy();
    const section = await screen.findByRole("region", { name: text.answers });
    expect(within(section).getByText("1. Available within a month?")).toBeTruthy();
    expect(within(section).getByText("Yes")).toBeTruthy();
    expect(within(section).getByText(text.yoursToAnswer)).toBeTruthy();
    // A written answer is copied for the site's form; a choice is ticked there, and one left to the user has none.
    fireEvent.click(within(section).getByRole("button", { name: text.copyAnswer(2) }));
    expect(writeText).toHaveBeenCalledWith("A triage agent.");
    for (const n of [1, 3]) expect(within(section).queryByRole("button", { name: text.copyAnswer(n) })).toBeNull();
    Reflect.deleteProperty(navigator, "clipboard");
  });

  it("opens from one button, then on the tab last shown", async () => {
    renderDetail({ ...detail, application_draft: written });
    const panel = await screen.findByRole("region", { name: text.title });
    expect(within(panel).getAllByRole("button").map((button) => button.textContent)).toEqual([text.open]);
    await openWindow(text.open);
    expect(screen.getByRole("tab", { name: text.tabMessage }).getAttribute("aria-selected")).toBe("true");
    fireEvent.click(screen.getByRole("tab", { name: text.tabCv }));
    fireEvent.click(screen.getByRole("button", { name: messages.ui.close }));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    await openWindow(text.open);
    expect(screen.getByRole("tab", { name: text.tabCv }).getAttribute("aria-selected")).toBe("true");
  });

  it("links where to apply, and marks the offer applied with its note kept", async () => {
    const candidate = { ...detail.offer.candidate, facts: { apply_url: "https://careers.example.com/jobs/1" } };
    const tracking = { ...detail.tracking, status: "interested", note: "Call on Monday" };
    renderDetail({ ...detail, offer: { ...detail.offer, candidate }, tracking });
    await openWindow();

    const actions = screen.getByRole("group", { name: text.applying });
    // On the tabs' row, without the hint on screen: it describes the group to screen readers.
    expect(screen.getByRole("tablist").parentElement?.contains(actions)).toBe(true);
    expect(actions.getAttribute("aria-describedby")).toBe("apply-hint");
    expect(document.getElementById("apply-hint")?.className).toContain("sr-only");
    const link = within(actions).getByRole("link", { name: messages.offers.applyOn("careers.example.com") });
    expect(link.getAttribute("href")).toBe("https://careers.example.com/jobs/1");
    fireEvent.click(within(actions).getByRole("button", { name: text.markApplied }));
    await waitFor(() => expect(within(actions).getByText(text.applied)).toBeTruthy());
    const put = sentRequests.find((request) => request.method === "PUT" && new URL(request.url).pathname.endsWith("/tracking"));
    expect(await put?.clone().json()).toEqual({ status: "applied", reason: null, note: "Call on Monday" });
    expect(within(actions).queryByRole("button", { name: text.markApplied })).toBeNull();
    // Once applied, nothing tells to apply any more.
    expect(actions.getAttribute("aria-describedby")).toBeNull();
    expect(document.getElementById("apply-hint")).toBeNull();
  });
});
