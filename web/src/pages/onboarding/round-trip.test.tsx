import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { Link, MemoryRouter, Route, Routes, useLocation } from "react-router";
import { describe, expect, it } from "vitest";

import { en as messages } from "@/i18n/en";
import { CriteriaPage } from "@/pages/criteria/criteria-page";
import { KeywordsPage } from "@/pages/keywords/keywords-page";
import { OnboardingPage } from "@/pages/onboarding/onboarding-page";
import { user } from "@/test/user";
import { answerApi, json, sentRequests } from "@/test/fake-api";

const text = messages.onboarding;
const MAX_AVOID = 40; // what the fake API accepts, to make it refuse a save

function Where() {
  const location = useLocation();
  return <p data-testid="where">{location.pathname}</p>;
}

/** The onboarding's steps, against an API that keeps what is saved; links stand for the menu and
 * the browser's back, which leave a step without its banner. */
function renderSteps(address: string, { profileExists = true, accepted = ["full_remote"], homeArea = null as { city_id: number; radius_km: number } | null } = {}) {
  let profile: Record<string, unknown> | null = profileExists
    ? {
        identity: { name: "Sam Example", title: "Data engineer", summary: "", skills: [], languages: ["en"] },
        looking_for: "- Data platform missions",
        avoid: "- Reporting only",
        contract_types: ["freelance"],
        work_mode: { accepted, countries: ["FR"], residence_country: "FR", home_area: homeArea },
        title_exclusions: [],
      }
    : null;
  let keywords = ["data engineer"];
  answerApi(async (request) => {
    const path = new URL(request.url).pathname;
    if (path === "/profile" && request.method === "PUT") {
      const body = await request.json();
      if (body.avoid.length > MAX_AVOID) return json({ detail: "invalid", issues: [{ field: "avoid", message: "too long" }] }, 422);
      profile = body;
    }
    if (path === "/profile") return profile ? json(profile) : json({ detail: "no profile yet" }, 404);
    if (path === "/profile/keywords" && request.method === "PUT") keywords = (await request.json()).keywords;
    if (path === "/profile/keywords") return json({ keywords });
    if (path === "/profile/keywords/proposal") return json(null);
    if (path === "/profile/keywords/generate")
      return json({ keywords: ["dbt"], title_exclusions: ["Intern"], looking_for: "- Data platform missions", avoid: "- Reporting only" });
    if (path === "/me") return json(user());
    return json({ detail: "not here" }, 404);
  });
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={[address]}>
        <Routes>
          <Route path="/onboarding" element={<OnboardingPage />} />
          <Route path="/criteria" element={<CriteriaPage />} />
          <Route path="/keywords" element={<KeywordsPage />} />
          <Route path="*" element={null} />
        </Routes>
        <Where />
        <Link to="/offers">Leave</Link>
        <Link to="/criteria?onboarding=1">To the criteria</Link>
        <Link to="/onboarding?step=profile">To the first step</Link>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

const profileSaves = () => sentRequests.filter((request) => request.method === "PUT" && new URL(request.url).pathname === "/profile");
const avoidField = async () => (await screen.findByLabelText(messages.lookingFor.avoidLabel)) as HTMLTextAreaElement;

describe("the onboarding's steps, back and forth", () => {
  it("keeps a text typed and not saved yet when the user goes back a step, and shows it again", async () => {
    renderSteps("/criteria?onboarding=1");
    fireEvent.change(await avoidField(), { target: { value: "- Reporting only\n- Night shifts" } });
    fireEvent.click(screen.getAllByRole("button", { name: text.back })[0]!);
    await waitFor(() => expect(screen.getByTestId("where").textContent).toBe("/profile"));
    // Saved on the way back, before the step changed, and once only.
    expect(profileSaves()).toHaveLength(1);

    fireEvent.click(screen.getByRole("link", { name: "To the criteria" }));
    expect((await avoidField()).value).toBe("- Reporting only\n- Night shifts");
  });

  it("keeps a text typed and not saved yet when the user leaves the step another way", async () => {
    renderSteps("/criteria?onboarding=1");
    fireEvent.change(await avoidField(), { target: { value: "- Cold calling" } });
    fireEvent.click(screen.getByRole("link", { name: "Leave" }));
    await waitFor(() => expect(profileSaves()).toHaveLength(1));

    fireEvent.click(screen.getByRole("link", { name: "To the criteria" }));
    await waitFor(async () => expect((await avoidField()).value).toBe("- Cold calling"));
  });

  it("lets the user go back once a refused text is cancelled", async () => {
    renderSteps("/criteria?onboarding=1");
    fireEvent.change(await avoidField(), { target: { value: "x".repeat(MAX_AVOID + 1) } });
    fireEvent.click(screen.getAllByRole("button", { name: text.back })[0]!);
    await waitFor(() => expect(profileSaves()).toHaveLength(1));
    expect(screen.getByTestId("where").textContent).toBe("/criteria"); // refused: the step stays

    fireEvent.click(await screen.findByRole("button", { name: messages.form.cancelField(messages.lookingFor.avoidLabel) }));
    fireEvent.click(screen.getAllByRole("button", { name: text.back })[0]!);
    await waitFor(() => expect(screen.getByTestId("where").textContent).toBe("/profile"));
  });

  it("keeps the AI's keyword suggestions and a keyword typed when the user goes back a step and comes back", async () => {
    renderSteps("/keywords?onboarding=1");
    fireEvent.click(await screen.findByRole("button", { name: messages.keywords.generate }));
    expect(await screen.findByRole("button", { name: messages.keywords.keep("dbt") })).toBeTruthy();
    const typed = screen.getByPlaceholderText(messages.keywords.add);
    fireEvent.change(typed, { target: { value: "data platform" } });
    fireEvent.blur(typed); // the click on "back" takes the focus away first

    fireEvent.click(screen.getAllByRole("button", { name: text.back })[0]!);
    await avoidField();
    fireEvent.click(screen.getAllByRole("button", { name: text.next })[0]!);

    const titleWords = await screen.findByRole("region", { name: messages.search.titleExclusions });
    expect(screen.getByRole("button", { name: messages.keywords.keep("dbt") })).toBeTruthy();
    expect(within(titleWords).getByRole("button", { name: messages.keywords.keep("Intern") })).toBeTruthy();
    expect(screen.getByRole("button", { name: messages.keywords.regenerate })).toBeTruthy();
    expect(screen.getByText("data platform")).toBeTruthy();
  });

  it("asks for the home area before the next step when the user accepts hybrid work", async () => {
    renderSteps("/criteria?onboarding=1", { accepted: ["full_remote", "hybrid"] });
    await avoidField();
    // Not before the user had a chance to choose it.
    expect(screen.queryByText(messages.workMode.homeAreaRequired)).toBeNull();
    fireEvent.click(screen.getAllByRole("button", { name: text.next })[0]!);

    expect(await screen.findByText(messages.workMode.homeAreaRequired)).toBeTruthy();
    await waitFor(() => expect(screen.getByTestId("where").textContent).toBe("/criteria"));
  });

  it("asks for the home city again when the city table no longer holds the one saved", async () => {
    // The API answers 404 for that city (`GET /cities/{id}`): a run would be refused for it.
    renderSteps("/criteria", { accepted: ["hybrid"], homeArea: { city_id: 1, radius_km: 30 } });
    expect(await screen.findByText(messages.workMode.homeAreaRequired)).toBeTruthy();
  });

  it("keeps what the first step holds when the user leaves it before the profile exists", async () => {
    renderSteps("/onboarding?step=profile", { profileExists: false });
    fireEvent.click(await screen.findByRole("button", { name: text.fillByHand }));
    fireEvent.change(screen.getByLabelText(messages.profile.identity.name), { target: { value: "Robin Sample" } });
    fireEvent.click(screen.getByRole("link", { name: "Leave" }));
    await waitFor(() => expect(screen.queryByLabelText(messages.profile.identity.name)).toBeNull());

    fireEvent.click(screen.getByRole("link", { name: "To the first step" }));
    expect(((await screen.findByLabelText(messages.profile.identity.name)) as HTMLInputElement).value).toBe("Robin Sample");
  });
});
