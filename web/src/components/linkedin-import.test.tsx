import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { LinkedinImportDialog } from "@/components/linkedin-import";
import { en as messages } from "@/i18n/en";
import { answerApi, json, sentRequests } from "@/test/fake-api";

const text = messages.linkedinImport;

function renderDialog(onImported: () => void) {
  const client = new QueryClient({ defaultOptions: { mutations: { retry: false } } });
  render(
    <QueryClientProvider client={client}>
      <LinkedinImportDialog lookingFor="Missions data." onImported={onImported} />
    </QueryClientProvider>,
  );
}

describe("re-importing the profile from LinkedIn", () => {
  it("says how to get the PDF, fills the fields from it, then closes", async () => {
    const identity = { name: "Sam Lee", title: "Data engineer", summary: "", skills: [], experiences: [], languages: ["en"] };
    answerApi(() => json({ identity, residence_country: "GB", looking_for: "", avoid: "", cost: { step: "profile_import", model: "m" } }));
    const onImported = vi.fn();
    renderDialog(onImported);

    fireEvent.click(screen.getByRole("button", { name: text.reimport }));
    expect(screen.getByRole("dialog", { name: text.dialogTitle })).toBeTruthy();
    expect(screen.getByText(text.steps[1] ?? "")).toBeTruthy();

    const pdf = new File(["%PDF-1.4 profile"], "Profile.pdf", { type: "application/pdf" });
    // Dropped, the file is analysed at once: no button to press.
    fireEvent.drop(screen.getByText(text.drop), { dataTransfer: { files: [pdf] } });

    expect(await screen.findByText(text.analysed)).toBeTruthy();
    expect(onImported).not.toHaveBeenCalled(); // until the window closes
    await waitFor(() => expect(onImported).toHaveBeenCalledWith(expect.objectContaining({ identity, residence_country: "GB" })), { timeout: 3000 });
    await waitFor(() => expect(screen.queryByRole("dialog", { name: text.dialogTitle })).toBeNull());
    expect(sentRequests.some((request) => new URL(request.url).pathname === "/identity/from-linkedin-pdf")).toBe(true);
  });

  it("sends no file the analysis cannot take: it says why instead", async () => {
    renderDialog(vi.fn());
    fireEvent.click(screen.getByRole("button", { name: text.reimport }));
    const notes = new File(["notes"], "notes.txt", { type: "text/plain" });
    fireEvent.drop(screen.getByText(text.drop), { dataTransfer: { files: [notes] } });

    expect((await screen.findByRole("alert")).textContent).toBe(text.unreadable);
    expect(sentRequests.some((request) => new URL(request.url).pathname === "/identity/from-linkedin-pdf")).toBe(false);
  });

  it("says what to do when the model provider refuses the app's key", async () => {
    answerApi(() => json({ detail: "the model provider refused the app's API key (cost $0.0000)", account_refusal: "model_key_refused" }, 502));
    renderDialog(vi.fn());

    fireEvent.click(screen.getByRole("button", { name: text.reimport }));
    const pdf = new File(["%PDF-1.4 profile"], "Profile.pdf", { type: "application/pdf" });
    fireEvent.drop(screen.getByText(text.drop), { dataTransfer: { files: [pdf] } });

    expect((await screen.findByRole("alert")).textContent).toBe(messages.errors.modelKeyRefused);
  });
});
