import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { describe, expect, it } from "vitest";

import { messages } from "@/messages";
import { ProfilePage } from "@/pages/profile/profile-page";
import { answerApi, json, sentRequests } from "@/test/fake-api";

const text = messages.profile.identity;

// A fictitious person.
const profile = {
  identity: { name: "Sam Example", title: "Data engineer", summary: "Pipelines.", skills: ["SQL"], experiences: [{ role: "Data engineer", company: "Acme", location: "", start: "2020", end: "2026", description: "Pipelines." }], languages: ["en"] },
  cv: { email: "", phone: "", location: "", links: [], education: [], certifications: [] },
  looking_for: "Data platform missions.",
  avoid: "",
  contract_types: ["freelance"],
  min_daily_rate: null,
  min_project_budget: null,
  title_exclusions: [],
  work_mode: { accepted: ["full_remote"], countries: ["FR"], residence_country: "FR" },
};

function renderProfile({ saveFails = false } = {}) {
  answerApi(async (request) => {
    const path = new URL(request.url).pathname;
    if (path === "/profile" && request.method === "PUT") return saveFails ? json({ detail: "down" }, 500) : json(await request.json());
    if (path === "/profile") return json(profile);
    return json({ detail: "not found" }, 404);
  });
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={client}>
      <MemoryRouter>
        <ProfilePage />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

async function sentProfiles() {
  const writes = sentRequests.filter((request) => request.method === "PUT");
  return Promise.all(writes.map((request) => request.json()));
}

describe("the profile page", () => {
  it("saves a position's dates with the positions, and an empty one is left out", async () => {
    renderProfile();
    fireEvent.change(await screen.findByLabelText(text.experienceStart), { target: { value: "Jan 2020" } });
    fireEvent.click(screen.getByRole("button", { name: text.addExperience }));
    fireEvent.click(screen.getByRole("button", { name: messages.form.saveField(text.experiences) }));

    expect(await screen.findByText(messages.form.saved)).toBeTruthy();
    const [sent] = await sentProfiles();
    expect(sent.identity.experiences).toEqual([{ ...profile.identity.experiences[0], start: "Jan 2020" }]);
  });

  it("saves what a CV shows besides, apart from who the user is", async () => {
    renderProfile();
    fireEvent.change(await screen.findByLabelText(messages.profile.cv.email), { target: { value: "sam@example.com" } });
    fireEvent.click(screen.getByRole("button", { name: messages.form.saveField(messages.profile.cv.email) }));

    expect(await screen.findByText(messages.form.saved)).toBeTruthy();
    const [sent] = await sentProfiles();
    expect(sent.cv.email).toBe("sam@example.com");
    expect(sent.identity).toEqual(profile.identity);
  });

  it("shows a Save button under a changed text, which saves that field only", async () => {
    renderProfile();
    fireEvent.change(await screen.findByLabelText(text.name), { target: { value: "Sam Other" } });
    fireEvent.change(screen.getByLabelText(text.jobTitle), { target: { value: "Data architect" } });
    expect(await sentProfiles()).toEqual([]);

    fireEvent.click(screen.getByRole("button", { name: messages.form.saveField(text.name) }));

    expect(await screen.findByText(messages.form.saved)).toBeTruthy();
    const [sent] = await sentProfiles();
    expect(sent.identity).toEqual({ ...profile.identity, name: "Sam Other" });
    expect(screen.queryByRole("button", { name: messages.form.saveField(text.name) })).toBeNull();
    // The title keeps its change and its button.
    expect((screen.getByLabelText(text.jobTitle) as HTMLInputElement).value).toBe("Data architect");
    expect(screen.getByRole("button", { name: messages.form.saveField(text.jobTitle) })).toBeTruthy();
  });

  it("puts a text back to its saved value on cancel", async () => {
    renderProfile();
    fireEvent.change(await screen.findByLabelText(text.summary), { target: { value: "Something else." } });
    fireEvent.click(screen.getByRole("button", { name: messages.form.cancelField(text.summary) }));

    expect((screen.getByLabelText(text.summary) as HTMLTextAreaElement).value).toBe("Pipelines.");
    expect(screen.queryByRole("button", { name: messages.form.saveField(text.summary) })).toBeNull();
  });

  it("keeps the user's change and says it was not saved when the save fails", async () => {
    renderProfile({ saveFails: true });
    fireEvent.click(await screen.findByRole("button", { name: messages.form.remove("SQL") }));

    expect(await screen.findByText(messages.form.saveFailed)).toBeTruthy();
    expect(screen.queryByRole("button", { name: messages.form.remove("SQL") })).toBeNull();
    expect(screen.queryByText(messages.form.saved)).toBeNull();
  });

  it("saves a skill removed at once", async () => {
    renderProfile();
    fireEvent.click(await screen.findByRole("button", { name: messages.form.remove("SQL") }));

    expect(await screen.findByText(messages.form.saved)).toBeTruthy();
    const [sent] = await sentProfiles();
    expect(sent.identity.skills).toEqual([]);
  });

  it("asks for the working languages right after the name, saying an offer in another is set aside", async () => {
    renderProfile();
    const languages = await screen.findByLabelText(text.languages);
    const labels = [...document.querySelectorAll("label")].map((label) => label.textContent);
    expect(labels.slice(0, 3)).toEqual([text.name, text.jobTitle, text.languages]);
    expect(document.getElementById(languages.getAttribute("aria-describedby") ?? "")?.textContent).toBe(text.languagesHint);
  });
});
