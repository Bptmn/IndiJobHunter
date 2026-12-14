import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { Link, MemoryRouter, Route, Routes, useLocation } from "react-router";
import { describe, expect, it } from "vitest";

import { OnboardingGate } from "@/components/onboarding-gate";
import { OnboardingSteps } from "@/components/onboarding-steps";
import { messages } from "@/messages";
import { useOnboarding } from "@/lib/queries";
import { answerApi, json, sentRequests } from "@/test/fake-api";

function Where() {
  const location = useLocation();
  return <p data-testid="where">{`${location.pathname}${location.search}`}</p>;
}

/** A step's page: its banner at the top, as each step's page shows it. */
function Step({ page }: { page: "criteria" | "keywords" }) {
  return <OnboardingSteps page={page} position="top" onNext={() => {}} />;
}

/** The pages behind the gate, once the API said where the onboarding stands (`step`), as the app
 * waits for it; links stand for the menu and the browser's back. */
function Pages() {
  const onboarding = useOnboarding();
  if (onboarding.isPending) return null;
  return (
    <OnboardingGate>
      <Routes>
        <Route path="/criteria" element={<Step page="criteria" />} />
        <Route path="/keywords" element={<Step page="keywords" />} />
        <Route path="*" element={<p>Another page</p>} />
      </Routes>
      <Where />
      <Link to="/history">To the history</Link>
      <Link to="/settings">To the settings</Link>
      <Link to="/faq">To the FAQ</Link>
      <Link to="/criteria?onboarding=1">Back to the criteria</Link>
    </OnboardingGate>
  );
}

function renderAt(address: string, step: string | null) {
  answerApi(async (request) => (request.method === "PUT" ? json(await request.json()) : json({ step })));
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={[address]}>
        <Pages />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

const keptSteps = () =>
  Promise.all(sentRequests.filter((request) => request.method === "PUT").map(async (request) => (await request.json()).step));

describe("the onboarding's gate", () => {
  it("opens the step the user is on when the app opens on another page (a reload of the inbox)", async () => {
    renderAt("/offers", "keywords");
    await waitFor(() => expect(screen.getByTestId("where").textContent).toBe("/keywords?onboarding=1"));
    expect(screen.getByText(messages.onboarding.keywordsStep, { exact: false })).toBeTruthy();
    expect(await keptSteps()).toEqual([]); // the step the API keeps already
  });

  it("brings the user back to their step from any page of the menu", async () => {
    renderAt("/keywords?onboarding=1", "keywords");
    fireEvent.click(await screen.findByRole("link", { name: "To the history" }));
    await waitFor(() => expect(screen.getByTestId("where").textContent).toBe("/keywords?onboarding=1"));
  });

  it("leads Settings and the FAQ back to the step too, as the onboarding is required to its end", async () => {
    for (const name of ["To the settings", "To the FAQ"]) {
      renderAt("/keywords?onboarding=1", "keywords");
      fireEvent.click(await screen.findByRole("link", { name }));
      await waitFor(() => expect(screen.getByTestId("where").textContent).toBe("/keywords?onboarding=1"));
      cleanup();
    }
  });

  it("keeps an earlier step the browser's back opened as the one the user is on", async () => {
    renderAt("/keywords?onboarding=1", "keywords");
    fireEvent.click(await screen.findByRole("link", { name: "Back to the criteria" }));
    await waitFor(() => expect(screen.getByTestId("where").textContent).toBe("/criteria?onboarding=1"));
    await waitFor(async () => expect(await keptSteps()).toEqual(["criteria"]));
    // The menu now leads back to that step.
    fireEvent.click(screen.getByRole("link", { name: "To the history" }));
    await waitFor(() => expect(screen.getByTestId("where").textContent).toBe("/criteria?onboarding=1"));
  });

  it("opens a step's page outside the onboarding once it ended", async () => {
    renderAt("/criteria?onboarding=1", null);
    await waitFor(() => expect(screen.getByTestId("where").textContent).toBe("/criteria"));
    fireEvent.click(screen.getByRole("link", { name: "To the history" }));
    await waitFor(() => expect(screen.getByTestId("where").textContent).toBe("/history"));
  });
});
