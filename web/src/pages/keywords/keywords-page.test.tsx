import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter, useLocation } from "react-router";
import { afterAll, beforeAll, describe, expect, it } from "vitest";

import { en as messages } from "@/i18n/en";
import { KeywordsPage } from "@/pages/keywords/keywords-page";
import { answerApi, json, sentRequests } from "@/test/fake-api";

const text = messages.keywords;

// jsdom lays nothing out: each keyword of the list gets a row of its own, 48 px high, so the
// keyboard sensor finds the row below.
const layout = Element.prototype.getBoundingClientRect;
beforeAll(() => {
  Element.prototype.getBoundingClientRect = function (this: Element) {
    const row = this.tagName === "LI" && this.parentElement ? [...this.parentElement.children].indexOf(this) : 0;
    return new DOMRect(0, row * 48, 400, 48);
  };
});
afterAll(() => {
  Element.prototype.getBoundingClientRect = layout;
});

function sentBodies(path: string) {
  const writes = sentRequests.filter((request) => request.method === "PUT" && new URL(request.url).pathname === path);
  return Promise.all(writes.map((request) => request.json()));
}

async function sentLists() {
  return (await sentBodies("/profile/keywords")).map((body) => body.keywords);
}

const PROFILE = { identity: { name: "Sam Example" }, title_exclusions: ["Stage"] };

/** Where the app is, path and query, for a step that leads to the next. */
function Location() {
  const location = useLocation();
  return <p data-testid="location">{`${location.pathname}${location.search}`}</p>;
}

function renderKeywords(
  saved: string[],
  proposal: string[] = [],
  titleWords: string[] = [],
  options: { unavailable?: boolean; generation?: number; address?: string; kept?: string[] } = {},
) {
  answerApi(async (request) => {
    const path = new URL(request.url).pathname;
    if (request.method === "PUT") return json(await request.json());
    if (path === "/profile") return json(PROFILE);
    if (path.endsWith("/proposal")) {
      // The proposal the API kept from before the page opened, if any.
      return json(options.kept ? { keywords: options.kept, title_exclusions: [], looking_for: "", avoid: "" } : null);
    }
    if (path.endsWith("/generate") && options.generation) return json({ detail: "failed" }, options.generation);
    if (path.endsWith("/generate")) return json({ keywords: proposal, title_exclusions: titleWords, looking_for: "", avoid: "" });
    return options.unavailable ? json({ detail: "unavailable" }, 503) : json({ keywords: saved });
  });
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={[options.address ?? "/keywords"]}>
        <KeywordsPage />
        <Location />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

describe("the keywords page", () => {
  it("shows the suggestions the API kept, after a reload, without asking the AI again", async () => {
    renderKeywords(["press relations"], [], [], { kept: ["social media"] });
    const keywordList = await screen.findByRole("region", { name: text.count(1, 10) });
    expect(await within(keywordList).findByRole("button", { name: text.keep("social media") })).toBeTruthy();
    expect(screen.getByRole("button", { name: text.regenerate })).toBeTruthy();
    expect(sentRequests.map((request) => new URL(request.url).pathname)).not.toContain("/profile/keywords/generate");
  });

  it("asks the AI from the page's header, its suggestions under each list", async () => {
    renderKeywords(["press relations"], ["social media"], ["Télévendeur"]);
    const generate = await screen.findByRole("button", { name: text.generate });
    // In the page's header, beside its title.
    const header = generate.closest("header") as HTMLElement;
    expect(within(header).getByRole("heading", { level: 1, name: messages.pages.keywords })).toBeTruthy();
    fireEvent.click(generate);

    const keywordList = await screen.findByRole("region", { name: text.count(1, 10) });
    expect(await within(keywordList).findByRole("button", { name: text.keep("social media") })).toBeTruthy();
    // The field that adds a keyword comes right under the list, before the suggestions.
    const field = within(keywordList).getByRole("textbox", { name: text.add });
    const suggestions = within(keywordList).getByRole("group", { name: `${text.suggestions}${messages.ui.colon}${text.count(1, 10)}` });
    expect(field.compareDocumentPosition(suggestions) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    const titleWords = screen.getByRole("region", { name: messages.search.titleExclusions });
    expect(within(titleWords).getByRole("button", { name: text.keep("Télévendeur") })).toBeTruthy();
    expect(within(header).getByRole("button", { name: text.regenerate })).toBeTruthy();
    // Each list's suggestions are named after it, and screen readers hear where they went.
    expect(screen.getByRole("group", { name: `${text.suggestions}${messages.ui.colon}${messages.search.titleExclusions}` })).toBeTruthy();
    expect(screen.getAllByRole("status").map((status) => status.textContent)).toContain(text.suggestionsReady);
  });

  it("leads the onboarding to its sources step, on the Sources page", async () => {
    renderKeywords(["press relations"], [], [], { address: "/keywords?onboarding=1" });
    const [next] = await screen.findAllByRole("button", { name: messages.onboarding.next });
    fireEvent.click(next!);
    await waitFor(() => expect(screen.getByTestId("location").textContent).toBe("/sources?onboarding=1"));
  });

  it("asks the AI from under the step's banner during the onboarding", async () => {
    renderKeywords(["press relations"], [], [], { address: "/keywords?onboarding=1" });
    const generate = await screen.findByRole("button", { name: text.generate });
    expect(generate.closest("header")).toBeNull();
    expect(generate.closest("section")).toBeNull(); // not in the banner
    const step = generate.previousElementSibling as HTMLElement;
    expect(within(step).getByText(new RegExp(messages.onboarding.keywordsStep))).toBeTruthy();
    expect(screen.getAllByRole("button", { name: text.generate })).toHaveLength(1); // not under the foot banner
  });

  it("keeps ten keywords at most, without asking who is signed in", async () => {
    const ten = Array.from({ length: 10 }, (_, n) => `keyword ${n}`);
    renderKeywords(ten);
    expect(await screen.findByText(text.full(10))).toBeTruthy();
    expect(sentRequests.some((request) => new URL(request.url).pathname === "/me")).toBe(false);
  });

  it("says that each keyword adds to a run's cost, with the button that tells how it adds up", async () => {
    renderKeywords(["press relations"]);
    expect(await screen.findByText(messages.costNote.keywords)).toBeTruthy();
    expect(screen.getByRole("button", { name: messages.costNote.link })).toBeTruthy();
  });

  it("says the list could not be loaded", async () => {
    renderKeywords(["press relations"], [], [], { unavailable: true });
    expect(await screen.findByText(text.loadFailed)).toBeTruthy();
    expect(screen.queryByRole("heading", { name: text.count(1, 10) })).toBeNull();
  });

  it("says in its own words when the suggestions could not be generated", async () => {
    renderKeywords(["press relations"], [], [], { generation: 502 });
    fireEvent.click(await screen.findByRole("button", { name: text.generate }));
    expect((await screen.findByRole("alert")).textContent).toBe(text.generateFailed);
  });

  it("keeps ten keywords at most, the AI's suggestions added one by one", async () => {
    const nine = Array.from({ length: 9 }, (_, n) => `keyword ${n}`);
    renderKeywords(nine, ["press relations", "social media"]);
    expect(await screen.findByText(text.count(9, 10))).toBeTruthy();

    fireEvent.click(screen.getByRole("button", { name: text.generate }));
    fireEvent.click(await screen.findByRole("button", { name: text.keep("press relations") }));
    expect(screen.getByText(text.count(10, 10))).toBeTruthy();
    expect(screen.getByText(text.full(10))).toBeTruthy();
    expect((screen.getByRole("button", { name: text.keep("social media") }) as HTMLButtonElement).disabled).toBe(true);
    expect(screen.queryByText("new")).toBeNull();
    await waitFor(async () => expect(await sentLists()).toEqual([[...nine, "press relations"]]));
  });

  it("adds a proposed title word to the profile's, which saves at once", async () => {
    renderKeywords(["press relations"], ["social media"], ["Télévendeur", "Stage"]);
    fireEvent.click(await screen.findByRole("button", { name: text.generate }));

    const keep = await screen.findByRole("button", { name: text.keep("Télévendeur") });
    const suggestions = screen.getByRole("group", { name: `${text.suggestions}${messages.ui.colon}${messages.search.titleExclusions}` });
    expect(within(suggestions).getByRole("button", { name: text.keep("Télévendeur") })).toBe(keep);
    // A word the profile already has is marked kept.
    expect(suggestions.textContent).toContain(`${text.kept}${messages.ui.colon}Stage`);
    fireEvent.click(keep);

    await waitFor(async () => expect((await sentBodies("/profile")).map((body) => body.title_exclusions)).toEqual([["Stage", "Télévendeur"]]));
    expect(await sentLists()).toEqual([]); // the keywords did not change
  });

  it("saves a keyword moved with the keyboard in its new place", async () => {
    renderKeywords(["alpha", "beta", "gamma"]);
    const handle = await screen.findByRole("button", { name: text.move("alpha") });
    handle.focus();
    fireEvent.keyDown(handle, { code: "Space", key: " " });
    // The sensor listens for the arrows once the pick-up is done.
    await new Promise((resolve) => setTimeout(resolve, 0));
    fireEvent.keyDown(handle, { code: "ArrowDown", key: "ArrowDown" });
    fireEvent.keyDown(handle, { code: "ArrowDown", key: "ArrowDown" });
    fireEvent.keyDown(handle, { code: "Space", key: " " });

    await waitFor(async () => expect(await sentLists()).toEqual([["beta", "gamma", "alpha"]]));
    expect(await screen.findByText(messages.form.saved)).toBeTruthy();
  });
});
