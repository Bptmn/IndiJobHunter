import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { RunFunnel } from "@/components/run-funnel";
import { TooltipProvider } from "@/components/ui/tooltip";
import { en as messages } from "@/i18n/en";
import type { FunnelStep, LearningStep, SourceShare } from "@/lib/run-funnel";

const text = messages.funnel.learning;

function renderLearning(step: LearningStep) {
  render(
    <TooltipProvider>
      <RunFunnel steps={[]} learning={step} />
    </TooltipProvider>,
  );
}

const done = (learning: LearningStep["learning"]): LearningStep => ({ state: "done", seconds: 4, learning });

describe("the learning step of a run's funnel", () => {
  it("names the step, with its explanation, while the run goes", () => {
    renderLearning({ state: "running", seconds: 2, learning: null });
    expect(screen.getByText(messages.run.stages.summarize_triage)).toBeTruthy();
    expect(screen.getByRole("button", { name: messages.funnel.about(messages.run.stages.summarize_triage) })).toBeTruthy();
  });

  it("says the triage did not change and the preferences learned are used again", () => {
    renderLearning(done({ outcome: "reused", decisions: 20, patterns: 4 }));
    expect(screen.getByText(text.reused(4))).toBeTruthy();
  });

  it("says when nothing clear was learned before", () => {
    renderLearning(done({ outcome: "reused", decisions: 20, patterns: 0 }));
    expect(screen.getByText(text.reused(0))).toBeTruthy();
  });

  it("says there are not enough triaged offers yet", () => {
    renderLearning(done({ outcome: "too_few", decisions: 2, patterns: 0 }));
    expect(screen.getByText(text.tooFew)).toBeTruthy();
  });

  it("says when learning could not be done", () => {
    renderLearning(done({ outcome: "failed", decisions: 20, patterns: 0 }));
    expect(screen.getByText(text.failed)).toBeTruthy();
  });
});

describe("the step a run is at", () => {
  it("is the current step for screen readers, which do not see its icon", () => {
    const step = (node: FunnelStep["node"], state: FunnelStep["state"]): FunnelStep => ({
      node,
      state,
      received: state === "waiting" ? null : 10,
      kept: state === "done" ? 10 : null,
      setAside: [],
      errors: 0,
      progress: null,
      seconds: null,
      sources: [],
      sourcesEnded: null,
    });
    render(
      <TooltipProvider>
        <RunFunnel steps={[step("collect_offers", "done"), step("pre_filter_offers", "running"), step("rate_relevance", "waiting")]} />
      </TooltipProvider>,
    );

    const current = screen.getAllByRole("listitem").filter((row) => row.getAttribute("aria-current") === "step");
    expect(current.map((row) => row.textContent?.includes(messages.run.stages.pre_filter_offers))).toEqual([true]);
  });
});

/** The funnel, with the deployment's sources known by name and without logos. */
function renderWithSources(steps: FunnelStep[]) {
  const client = new QueryClient();
  const named = (name: string, display_name: string) => ({ name, display_name, description: { en: "", fr: "" } });
  client.setQueryData(["sources"], [named("free_work", "Free-Work"), named("codeur", "Codeur"), named("linkedin", "LinkedIn")]);
  render(
    <QueryClientProvider client={client}>
      <TooltipProvider>
        <RunFunnel steps={steps} />
      </TooltipProvider>
    </QueryClientProvider>,
  );
}

describe("the sources of a step that reads the sites", () => {
  const collection = (sources: SourceShare[]): FunnelStep => ({
    node: "collect_offers",
    state: "running",
    received: 146,
    kept: 146,
    setAside: [],
    errors: 0,
    progress: { finished: 2, total: 3 },
    seconds: 600,
    sources,
    sourcesEnded: null,
  });

  it("shows each source's offers, those still reading with their time, and those that failed", () => {
    renderWithSources([
      collection([
        { source: "free_work", state: "done", count: 146, total: null, seconds: null },
        { source: "codeur", state: "failed", count: 0, total: null, seconds: null },
        { source: "linkedin", state: "reading", count: 0, total: null, seconds: 545 },
      ]),
    ]);
    const [done, failed, reading] = screen.getAllByRole("listitem").slice(1);
    expect(done!.textContent).toBe(`Free-Work146${messages.funnel.source.offers(146)}`);
    expect(failed!.textContent).toBe(`Codeur${messages.funnel.source.failed}`);
    expect(reading!.textContent).toBe(`LinkedIn${messages.funnel.source.reading}9 min 5 s`);
  });

  it("shows the detail pages each source went through out of those it has to, even once stopped", () => {
    const details = (state: SourceShare["state"]): FunnelStep => ({
      ...collection([{ source: "linkedin", state, count: 37, total: 94, seconds: null }]),
      node: "fetch_offer_details",
    });
    renderWithSources([details("reading"), details("stopped")]);
    const [, reading, , stopped] = screen.getAllByRole("listitem");
    expect(reading!.textContent).toBe(`LinkedIn37 / 94${messages.funnel.source.pages}`);
    expect(stopped!.textContent).toBe(`LinkedIn37 / 94${messages.funnel.source.pages}`);
  });

  it("spins for a source's pages only while some are left", () => {
    const details = (count: number): FunnelStep => ({
      ...collection([{ source: "linkedin", state: "reading", count, total: 11, seconds: null }]),
      node: "fetch_offer_details",
    });
    renderWithSources([details(8), details(11)]);
    const [, left, , none] = screen.getAllByRole("listitem");
    expect(left!.querySelector(".animate-spin")).not.toBeNull();
    expect(none!.querySelector(".animate-spin")).toBeNull();
  });

  it("fills the collection's bar source by source", () => {
    renderWithSources([{ ...collection([]), sourcesEnded: { done: 2, failed: 1, total: 8 } }]);
    const [done, failed, reading] = Array.from(screen.getAllByRole("listitem")[0]!.querySelectorAll<HTMLElement>(".h-3 > span"));
    expect([done!.style.width, failed!.style.width, reading!.style.width]).toEqual(["25%", "12.5%", "62.5%"]);
  });

  it("says a collection still reading when the run stopped was interrupted", () => {
    renderWithSources([collection([{ source: "linkedin", state: "stopped", count: 0, total: null, seconds: null }])]);
    expect(screen.getAllByRole("listitem")[1]!.textContent).toBe(`LinkedIn${messages.funnel.source.stopped}`);
  });
});
