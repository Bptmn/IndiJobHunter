import { fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { PageErrorBoundary } from "@/components/page-error-boundary";
import { en as messages } from "@/i18n/en";

function BrokenPage(): never {
  throw new Error("offer.score is undefined");
}

afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe("a page that fails", () => {
  it("says so with what failed and a reload button, and the next page starts afresh", () => {
    // React reports the caught error on the console: expected here.
    vi.spyOn(console, "error").mockImplementation(() => {});
    const { rerender } = render(
      <PageErrorBoundary key="/offers">
        <BrokenPage />
      </PageErrorBoundary>,
    );

    expect(screen.getByRole("alert").textContent).toContain(messages.pageError.title);
    expect(screen.getByText("offer.score is undefined")).toBeTruthy();
    const reload = vi.fn();
    vi.stubGlobal("location", { ...window.location, reload });
    fireEvent.click(screen.getByRole("button", { name: messages.pageError.reload }));
    expect(reload).toHaveBeenCalledOnce();

    // The shell keys the boundary by the page's address.
    rerender(
      <PageErrorBoundary key="/history">
        <p>The history</p>
      </PageErrorBoundary>,
    );
    expect(screen.getByText("The history")).toBeTruthy();
    expect(screen.queryByRole("alert")).toBeNull();
  });
});
