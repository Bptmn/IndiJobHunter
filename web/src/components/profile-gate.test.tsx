import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, render, screen } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router";
import { describe, expect, it } from "vitest";

import { ProfileGate } from "@/components/profile-gate";
import { en as messages } from "@/i18n/en";
import { answerApi, json } from "@/test/fake-api";

function renderGate(profileAnswer: () => Response) {
  answerApi(profileAnswer);
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={["/offers"]}>
        <Routes>
          <Route path="/offers" element={<ProfileGate title="Offers">{<p>The page</p>}</ProfileGate>} />
          <Route path="/onboarding" element={<p>The onboarding</p>} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
  return client;
}

describe("the profile gate", () => {
  it("shows the page once the profile exists", async () => {
    renderGate(() => json({ identity: { name: "Sam Example" } }));
    expect(await screen.findByText("The page")).toBeTruthy();
  });

  it("sends to the onboarding before the profile exists", async () => {
    renderGate(() => json({ detail: "no profile yet" }, 404));
    expect(await screen.findByText("The onboarding")).toBeTruthy();
  });

  it("says a failed request is not a missing profile", async () => {
    renderGate(() => json({ detail: "down" }, 500));
    expect(await screen.findByText(messages.profile.loadFailed)).toBeTruthy();
  });

  it("keeps the page when a later refresh fails", async () => {
    // The API answers once, then is down (a redeployment while the tab was in the background).
    let up = true;
    const client = renderGate(() => (up ? json({ identity: { name: "Sam Example" } }) : json({ detail: "down" }, 502)));
    await screen.findByText("The page");

    up = false;
    await act(() => client.refetchQueries());
    expect(client.getQueryState(["profile"])?.status).toBe("error");
    // The page hears of the failure on the next task, as TanStack Query notifies its observers.
    await act(() => new Promise((resolve) => setTimeout(resolve, 0)));

    expect(screen.getByText("The page")).toBeTruthy();
    expect(screen.queryByText(messages.profile.loadFailed)).toBeNull();
  });
});
