import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render as renderScreen, screen, within } from "@testing-library/react";
import { useState, type ReactElement } from "react";
import { describe, expect, it, vi } from "vitest";

import type { Schemas } from "@/api/client";
import { NO_FILTERS, readFilters, writeFilters, type InboxFilters } from "@/lib/inbox-filters";
import { InboxFiltersButton } from "@/pages/offers/inbox-filters";
import { answerApi, json } from "@/test/fake-api";

// The sources' names come from the API, as the interface knows no source.
const SOURCES = [
  { name: "free_work", display_name: "Free-Work", logo: null, logo_on_dark: null },
  { name: "codeur", display_name: "Codeur.com", logo: null, logo_on_dark: null },
];

function render(screenToRender: ReactElement) {
  answerApi(() => json(SOURCES));
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return renderScreen(<QueryClientProvider client={client}>{screenToRender}</QueryClientProvider>);
}

// The counts the API answers with France chosen: 20 remote offers in all, 10 of them in France,
// no permanent contract among the French ones, and Belgium chosen by none.
const COUNTS: Schemas["FilterCounts"] = {
  work_mode: { full_remote: 10, hybrid: 8, onsite: 0, unknown: 6 },
  country: [
    { country: "FR", count: 24 },
    { country: "GB", count: 6 },
    { country: "BE", count: 0 },
    { country: "unknown", count: 2 },
  ],
  period: { "24h": 0, "7d": 9, "30d": 24 },
  contract: { freelance: 24, permanent: 0, unknown: 3 },
  pay: { rate: 9, fixed_price: 0, unknown: 15 },
  duration: { short: 4, intermediate: 0, long: 14, unknown: 6 },
  workload: { full_time: 11, part_time: 0, unknown: 13 },
  source: [
    { source: "free_work", count: 20 },
    { source: "codeur", count: 0 },
  ],
};
const IN_FRANCE: InboxFilters = { ...NO_FILTERS, countries: ["FR"] };

function openFilters(filters: InboxFilters = IN_FRANCE, onChange = vi.fn()) {
  render(<InboxFiltersButton filters={filters} counts={COUNTS} shown={24} onChange={onChange} />);
  fireEvent.click(screen.getByRole("button", { name: /Filters/ }));
  return onChange;
}

function group(name: string) {
  return within(screen.getByRole("group", { name }));
}

describe("the inbox's filters", () => {
  it("names how many choices are made on the button", () => {
    render(<InboxFiltersButton filters={{ ...IN_FRANCE, period: "7d" }} counts={COUNTS} shown={9} onChange={vi.fn()} />);
    expect(screen.getByRole("button", { name: "Filters · 2" })).toBeTruthy();
  });

  it("shows how many offers each choice would show, in parentheses", () => {
    openFilters();
    expect(group("Work mode").getByRole("button", { name: "Full remote (10)" })).toBeTruthy();
    expect(group("Location").getByRole("button", { name: "France (24)" }).getAttribute("aria-pressed")).toBe("true");
    expect(group("Location").getByRole("button", { name: "Not stated (2)" })).toBeTruthy();
    expect(group("Publication date").getByRole("button", { name: "7 days (9)" })).toBeTruthy();
    expect(group("Contract type").getByRole("button", { name: "Permanent (0)" })).toBeTruthy();
    expect(screen.getByRole("button", { name: "Show 24 offers" })).toBeTruthy();
  });

  it("greys out a choice that would show no offer, but not one already chosen", () => {
    openFilters({ ...IN_FRANCE, countries: ["FR", "BE"] });
    const disabled = (name: string) => (screen.getByRole("button", { name }) as HTMLButtonElement).disabled;
    expect(disabled("On site (0)")).toBe(true);
    expect(disabled("Permanent (0)")).toBe(true);
    expect(disabled("24 hours (0)")).toBe(true);
    expect(disabled("Belgium (0)")).toBe(false); // chosen: it can be cleared
    expect(disabled("Hybrid (8)")).toBe(false);
  });

  it("adds a choice to those of its filter, and takes a chosen one out", () => {
    const onChange = openFilters();
    fireEvent.click(screen.getByRole("button", { name: "United Kingdom (6)" }));
    expect(onChange).toHaveBeenLastCalledWith({ ...IN_FRANCE, countries: ["FR", "GB"] });
    fireEvent.click(screen.getByRole("button", { name: "France (24)" }));
    expect(onChange).toHaveBeenLastCalledWith({ ...IN_FRANCE, countries: [] });
  });

  it("keeps one publication period, cleared when chosen again", () => {
    const onChange = openFilters({ ...IN_FRANCE, period: "30d" });
    fireEvent.click(screen.getByRole("button", { name: "7 days (9)" }));
    expect(onChange).toHaveBeenLastCalledWith({ ...IN_FRANCE, period: "7d" });
    fireEvent.click(screen.getByRole("button", { name: "30 days (24)" }));
    expect(onChange).toHaveBeenLastCalledWith({ ...IN_FRANCE, period: null });
  });

  it("clears every choice at once", () => {
    const onChange = openFilters({ ...IN_FRANCE, workModes: ["hybrid"], contracts: ["unknown"] });
    fireEvent.click(screen.getByRole("button", { name: "Clear all" }));
    expect(onChange).toHaveBeenLastCalledWith(NO_FILTERS);
  });

  it("closes once the user asks to see the offers", () => {
    function Inbox() {
      const [filters, setFilters] = useState(IN_FRANCE);
      return <InboxFiltersButton filters={filters} counts={COUNTS} shown={24} onChange={setFilters} />;
    }
    render(<Inbox />);
    fireEvent.click(screen.getByRole("button", { name: /Filters/ }));
    fireEvent.click(screen.getByRole("button", { name: "Show 24 offers" }));
    expect(screen.queryByRole("group", { name: "Work mode" })).toBeNull();
  });

  it("filters on the pay, a fixed price greyed out when none of the offers has one", () => {
    const onChange = openFilters();
    const pay = group("Pay");
    expect((pay.getByRole("button", { name: "Fixed price (0)" }) as HTMLButtonElement).disabled).toBe(true);
    fireEvent.click(pay.getByRole("button", { name: "Daily, hourly or monthly rate (9)" }));
    expect(onChange).toHaveBeenLastCalledWith({ ...IN_FRANCE, pay: ["rate"] });
  });

  it("names each source as the API does, with its count", async () => {
    const onChange = openFilters();
    const sources = group("Source");
    fireEvent.click(await sources.findByRole("button", { name: "Free-Work (20)" }));
    expect(onChange).toHaveBeenLastCalledWith({ ...IN_FRANCE, sources: ["free_work"] });
    expect((sources.getByRole("button", { name: "Codeur.com (0)" }) as HTMLButtonElement).disabled).toBe(true);
  });

  it("filters on the mission's duration, with its count", async () => {
    const onChange = openFilters();
    const durations = group("Duration");
    fireEvent.click(await durations.findByRole("button", { name: "6 months or more (14)" }));
    expect(onChange).toHaveBeenLastCalledWith({ ...IN_FRANCE, durations: ["long"] });
    expect((durations.getByRole("button", { name: "2 to 6 months (0)" }) as HTMLButtonElement).disabled).toBe(true);
  });

  it("filters on how much of a week a mission takes", async () => {
    const onChange = openFilters();
    const workloads = group("Workload");
    fireEvent.click(await workloads.findByRole("button", { name: "Full time (11)" }));
    expect(onChange).toHaveBeenLastCalledWith({ ...IN_FRANCE, workloads: ["full_time"] });
    expect((workloads.getByRole("button", { name: "Part time (0)" }) as HTMLButtonElement).disabled).toBe(true);
  });

  it("keeps its choices in the address and drops a value the API would refuse", () => {
    const filters: InboxFilters = {
      period: "24h",
      workModes: ["full_remote", "unknown"],
      countries: ["FR", "150", "unknown"],
      contracts: ["freelance"],
      pay: ["fixed_price", "unknown"],
      durations: ["long", "unknown"],
      workloads: ["full_time", "unknown"],
      sources: ["codeur"],
    };
    const params = writeFilters(new URLSearchParams("status=interested&offer=o1"), filters);
    expect(params.get("status")).toBe("interested");
    expect(readFilters(params)).toEqual(filters);
    const odd = new URLSearchParams("period=all&mode=remote&mode=hybrid&mode=hybrid&country=France&contract=internship&pay=hourly&duration=forever&workload=always&source=Free-Work");
    expect(readFilters(odd)).toEqual({ ...NO_FILTERS, workModes: ["hybrid"] });
  });
});
