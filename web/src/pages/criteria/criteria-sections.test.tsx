import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { describe, expect, it, vi } from "vitest";

import type { Schemas } from "@/api/client";
import { en as messages } from "@/i18n/en";
import { MissionsSection, PaySection, WorkModeSection } from "@/pages/criteria/criteria-sections";
import { answerApi, json } from "@/test/fake-api";

const text = messages.search;

function renderSections(contractTypes: Schemas["ContractType"][], guessed = false) {
  const profile = {
    looking_for: "Data platform missions.",
    avoid: "",
    contract_types: contractTypes,
    min_daily_rate: 500,
    min_project_budget: null,
    title_exclusions: ["Stage"],
  } as unknown as Schemas["Profile"];
  const props = { profile, onChange: () => {}, field: () => ({ errors: [] }) };
  render(
    <>
      <MissionsSection {...props} guessed={guessed} />
      <PaySection {...props} />
    </>,
  );
}

describe("the search criteria", () => {
  it("asks what the user looks for and avoids; the title words are on the keywords page", () => {
    renderSections(["freelance"]);

    const missions = screen.getByRole("heading", { name: text.missionsTitle }).closest("section");
    expect(missions?.querySelector("#looking-for")).toBeTruthy();
    expect(missions?.querySelector("#avoid")).toBeTruthy();
    expect(screen.queryByLabelText(text.titleExclusions)).toBeNull();
  });

  it("says beside them when what the user looks for and avoids was guessed from LinkedIn", () => {
    renderSections(["freelance"]);
    expect(screen.queryByText(messages.lookingFor.guessed)).toBeNull();
    renderSections(["freelance"], true);
    expect(screen.getByText(messages.lookingFor.guessed)).toBeTruthy();
  });

  it("offers no contract type, and the rate and budget minimums for a freelance profile", () => {
    renderSections(["freelance"]);

    expect(screen.queryByRole("group", { name: /contract/i })).toBeNull();
    expect(screen.queryByText(/contract/i)).toBeNull();
    expect(screen.getByLabelText(text.minDailyRate)).toBeTruthy();
    expect(screen.getByLabelText(text.minProjectBudget)).toBeTruthy();
  });

  it("hides the pay section from a profile that does not accept freelance", () => {
    renderSections(["permanent"]);

    expect(screen.queryByRole("heading", { name: text.payTitle })).toBeNull();
    expect(screen.queryByLabelText(text.minDailyRate)).toBeNull();
    expect(screen.getByRole("heading", { name: text.missionsTitle })).toBeTruthy();
  });
});

describe("the work modes", () => {
  it("are a named group of buttons, each saying whether it is accepted", async () => {
    const profile = { work_mode: { accepted: ["full_remote"], countries: ["FR"], residence_country: "FR" } } as unknown as Schemas["Profile"];
    render(
      <QueryClientProvider client={new QueryClient()}>
        <MemoryRouter>
          <WorkModeSection profile={profile} onChange={() => {}} field={() => ({ errors: [] })} />
        </MemoryRouter>
      </QueryClientProvider>,
    );

    const modes = screen.getByRole("group", { name: messages.workMode.accepted });
    expect(within(modes).getByRole("button", { name: messages.facts.fullRemote, pressed: true })).toBeTruthy();
    expect(within(modes).getByRole("button", { name: messages.facts.hybrid, pressed: false })).toBeTruthy();
  });
});

describe("the home area", () => {
  const lyon = { id: 2996944, name: "Lyon", region: "Auvergne-Rhône-Alpes", country: "FR" };

  const lons = { id: 2997577, name: "Lons-le-Saunier", region: "Bourgogne-Franche-Comté", country: "FR" };

  function renderWorkMode(
    workMode: Partial<Schemas["WorkModePolicy"]>,
    onChange: (path: string, value: unknown) => void = () => {},
    held: Record<string, Promise<void>> = {},
  ) {
    answerApi(async (request) => {
      const url = new URL(request.url);
      const query = url.searchParams.get("query") ?? "";
      if (url.pathname === "/cities") {
        await held[query];
        return json(query === "lyo" ? [lyon] : query === "l" ? [lons] : []);
      }
      if (url.pathname === "/cities/2996944") return json(lyon);
      return json({ detail: "not found" }, 404);
    });
    const profile = { work_mode: { countries: ["FR"], residence_country: "FR", ...workMode } } as unknown as Schemas["Profile"];
    render(
      <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
        <MemoryRouter>
          <WorkModeSection profile={profile} onChange={onChange} field={() => ({ errors: [] })} />
        </MemoryRouter>
      </QueryClientProvider>,
    );
  }

  it("is asked only of a profile that accepts hybrid or on-site work", () => {
    renderWorkMode({ accepted: ["full_remote"] });
    expect(screen.queryByLabelText(messages.workMode.homeArea)).toBeNull();
  });

  it("alone says where the user works when they refuse full remote: no countries, residence nor time zones", () => {
    renderWorkMode({ accepted: ["hybrid", "onsite"] });
    expect(screen.getByLabelText(messages.workMode.homeArea)).toBeTruthy();
    expect(screen.getByText(messages.workMode.homeAreaOnly, { exact: false })).toBeTruthy();
    expect(screen.queryByLabelText(messages.workMode.countries)).toBeNull();
    expect(screen.queryByLabelText(messages.workMode.residence)).toBeNull();
    expect(screen.queryByLabelText(messages.workMode.timeZones)).toBeNull();
  });

  it("takes a city found as one types its name, at the default distance", async () => {
    const onChange = vi.fn();
    renderWorkMode({ accepted: ["full_remote", "hybrid"] }, onChange);

    fireEvent.change(screen.getByLabelText(messages.workMode.homeArea), { target: { value: "lyo" } });
    fireEvent.mouseDown(await screen.findByRole("option", { name: "Lyon, Auvergne-Rhône-Alpes, France" }));
    expect(onChange).toHaveBeenCalledWith("work_mode.home_area", { city_id: 2996944, radius_km: 30 });
  });

  it("chooses on Enter from the answer to what was typed, not the list before it", async () => {
    const onChange = vi.fn();
    let answerLyo: () => void = () => {};
    const lyoHeld = new Promise<void>((resolve) => (answerLyo = resolve));
    renderWorkMode({ accepted: ["hybrid"] }, onChange, { lyo: lyoHeld });
    const input = screen.getByLabelText(messages.workMode.homeArea);

    fireEvent.change(input, { target: { value: "l" } });
    expect(await screen.findByRole("option", { name: "Lons-le-Saunier, Bourgogne-Franche-Comté, France" })).toBeTruthy();
    fireEvent.change(input, { target: { value: "lyo" } }); // its answer is on its way
    fireEvent.keyDown(input, { key: "Enter" });
    expect(onChange).not.toHaveBeenCalled(); // not Lons-le-Saunier, the list before it

    await act(async () => answerLyo());
    await waitFor(() => expect(onChange).toHaveBeenCalledWith("work_mode.home_area", { city_id: 2996944, radius_km: 30 }));
    expect(onChange).toHaveBeenCalledTimes(1);
  });

  it("shows the chosen city by its name, and changes its distance", async () => {
    const onChange = vi.fn();
    renderWorkMode({ accepted: ["onsite"], home_area: { city_id: 2996944, radius_km: 30 } }, onChange);

    expect(await screen.findByDisplayValue("Lyon, Auvergne-Rhône-Alpes, France")).toBeTruthy();
    fireEvent.change(screen.getByLabelText(messages.workMode.radius), { target: { value: "50" } });
    expect(onChange).toHaveBeenCalledWith("work_mode.home_area", { city_id: 2996944, radius_km: 50 });
  });
});

describe("the country the user lives in", () => {
  it("is one country among the world's, named in the interface's language, never a region", () => {
    const profile = { work_mode: { accepted: ["full_remote"], countries: ["FR", "150"], residence_country: "FR" } } as unknown as Schemas["Profile"];
    const onChange = vi.fn();
    render(
      <QueryClientProvider client={new QueryClient()}>
        <MemoryRouter>
          <WorkModeSection profile={profile} onChange={onChange} field={() => ({ errors: [] })} />
        </MemoryRouter>
      </QueryClientProvider>,
    );
    // Beside the places searched, what each one adds to a run's cost, and where that is told.
    expect(screen.getByText(messages.costNote.countries)).toBeTruthy();
    expect(screen.getByRole("link", { name: messages.costNote.link }).getAttribute("href")).toBe("/faq#cost");

    const residence = screen.getByLabelText<HTMLSelectElement>(messages.workMode.residence);
    expect(residence.value).toBe("FR");
    const choices = within(residence).getAllByRole("option").map((option) => (option as HTMLOptionElement).value);
    expect(choices).toContain("PL");
    expect(choices).not.toContain("150");
    expect(choices).not.toContain("001");
    fireEvent.change(residence, { target: { value: "PL" } });
    expect(onChange).toHaveBeenCalledWith("work_mode.residence_country", "PL");
  });
});
