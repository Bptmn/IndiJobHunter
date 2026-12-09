import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, render, renderHook, screen, waitFor } from "@testing-library/react";
import type { ReactNode } from "react";
import { afterEach, describe, expect, it } from "vitest";

import { setLanguage, useMessages } from "@/i18n";
import { en } from "@/i18n/en";
import { fr } from "@/i18n/fr";
import { formatDay, formatEffort, formatPay, formatUsd } from "@/lib/format";
import { useChooseLanguage, useLanguageSync } from "@/lib/language";
import { useUser } from "@/lib/queries";
import { answerApi, json, sentRequests } from "@/test/fake-api";

/** The shape of a dictionary: its keys, the kind of each value, and the length of each list. */
function shape(value: unknown): unknown {
  if (Array.isArray(value)) return value.map(shape);
  if (value && typeof value === "object") {
    return Object.fromEntries(Object.entries(value).map(([key, inner]) => [key, shape(inner)]));
  }
  return typeof value;
}

function wrapper({ children }: { children: ReactNode }) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } });
  return <QueryClientProvider client={client}>{children}</QueryClientProvider>;
}


afterEach(() => setLanguage("en"));

describe("the languages of the interface", () => {
  it("has the same texts in French as in English, lists included", () => {
    expect(shape(fr)).toEqual(shape(en));
  });

  it("is English by default, and switches the texts, the formats and the page's language", () => {
    function Title() {
      return <h1>{useMessages().nav.offers}</h1>;
    }
    render(<Title />);
    expect(screen.getByRole("heading").textContent).toBe("Offers");
    expect(formatUsd(0.25)).toBe("$0.25");
    expect(formatPay({ daily_rate_min: 4000, daily_rate_max: 4000 }).text).toBe("4,000 €/day");
    const hourly = formatPay({ hourly_rate_min: 40, hourly_rate_max: 55, hourly_rate_currency: "GBP", budget_min: 900 });
    expect([hourly.text, hourly.label]).toEqual(["40–55 £/h", "Hourly rate"]); // in place of the budget
    expect(formatPay({ budget_min: 900, budget_max: 1500, budget_currency: "USD" }).text).toBe("Fixed price 900–1,500 $");
    expect(formatPay({ budget_max: 4000 }).text).toBe("Fixed price ≤ 4,000 €"); // euros without a currency
    const monthly = { monthly_pay_min: 2500, monthly_pay_max: 2500, monthly_pay_currency: "USD", monthly_pay_per_day_min: 125, monthly_pay_per_day_max: 125 };
    expect([formatPay(monthly).text, formatPay(monthly).label]).toEqual(["2,500 $/month, ≈ 125 $/day", "Monthly pay"]);
    expect(formatPay({ monthly_pay_max: 4000 }).text).toBe("≤ 4,000 €/month"); // a salary pays no figure a day
    const effort = { counted: "Two integrations.", effort_days_min: 20, effort_days_max: 35 };
    expect(formatEffort(effort, 3000, "USD")).toBe("20–35 days of work, ≈ 150 $/day"); // over the fewest days
    expect(formatEffort({ ...effort, effort_days_min: null, effort_days_max: null }, 3000, "USD")).toBeNull();
    // A single figure is both bounds, and the days keep their decimal: the rate the filter compared.
    expect(formatEffort({ ...effort, effort_days_min: null, effort_days_max: 20 }, 3000, "USD")).toBe("20 days of work, ≈ 150 $/day");
    expect(formatEffort({ ...effort, effort_days_min: 7.5, effort_days_max: 15 }, 3000, null)).toBe("7.5–15 days of work, ≈ 400 €/day");

    act(() => setLanguage("fr"));
    expect(screen.getByRole("heading").textContent).toBe("Offres");
    expect(document.documentElement.lang).toBe("fr");
    expect(localStorage.getItem("indijobhunter.language")).toBe("fr");
    expect(formatUsd(0.25)).toMatch(/^0,25\s\$$/); // a narrow no-break space before the sign
    expect(formatDay("2026-10-22T10:00:00Z", new Date("2026-11-04T10:00:00Z"))).toBe("22 oct.");
    expect(formatEffort({ counted: "", effort_days_min: 7.5, effort_days_max: 15 }, 3000, null)).toBe("7,5–15 jours de travail, ≈ 400 €/jour");
    expect(formatPay({ monthly_pay_max: 9000, monthly_pay_per_day_max: 450 }).text).toMatch(/^≤ 9\s000 €\/mois, ≈ 450 €\/jour$/);
  });

  it("saves this browser's language when the user has not chosen yet", async () => {
    answerApi((request) => (request.method === "PUT" ? json({ language: "en" }) : json({ language: null })));
    renderHook(() => useLanguageSync(), { wrapper });
    await waitFor(() => expect(sentRequests.some((request) => request.method === "PUT")).toBe(true));
    const saved = sentRequests.find((request) => request.method === "PUT");
    expect(new URL(saved?.url ?? "").pathname).toBe("/me/language");
    expect(await saved?.json()).toEqual({ language: "en" });
  });

  it("keeps a demo visitor's language in their browser, as every visitor shares its settings", async () => {
    answerApi(() => json({ language: null, demo: true }));
    const { result } = renderHook(() => ({ sync: useLanguageSync(), choose: useChooseLanguage(), user: useUser() }), { wrapper });
    await waitFor(() => expect(result.current.user.isSuccess).toBe(true));
    act(() => result.current.choose("fr"));
    expect(document.documentElement.lang).toBe("fr");
    await new Promise((resolve) => setTimeout(resolve, 20));
    expect(sentRequests.every((request) => request.method === "GET")).toBe(true);
  });

  it("switches to the saved language on a new device", async () => {
    answerApi(() => json({ language: "fr" }));
    renderHook(() => useLanguageSync(), { wrapper });
    await waitFor(() => expect(document.documentElement.lang).toBe("fr"));
    expect(sentRequests.every((request) => request.method === "GET")).toBe(true);
  });
});
