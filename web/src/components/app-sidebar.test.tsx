import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, renderHook, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { describe, expect, it } from "vitest";

import { AppSidebar } from "@/components/app-sidebar";
import { SidebarProvider } from "@/components/ui/sidebar";
import { TooltipProvider } from "@/components/ui/tooltip";
import { en as messages } from "@/i18n/en";
import { useSignedOut } from "@/lib/session";
import { answerApi, sentRequests } from "@/test/fake-api";

function renderMenu() {
  const client = new QueryClient({ defaultOptions: { mutations: { retry: false } } });
  render(
    <QueryClientProvider client={client}>
      <MemoryRouter>
        <TooltipProvider>
          <SidebarProvider>
            <AppSidebar />
          </SidebarProvider>
        </TooltipProvider>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

describe("the menu", () => {
  it("lists the pages in their order, the sources a page of their own", () => {
    renderMenu();
    const links = screen.getAllByRole("link").map((link) => [link.textContent, link.getAttribute("href")]);
    expect(links).toEqual([
      [messages.nav.offers, "/offers"],
      [messages.nav.profile, "/profile"],
      [messages.nav.criteria, "/criteria"],
      [messages.nav.keywords, "/keywords"],
      [messages.nav.sources, "/sources"],
      [messages.nav.history, "/history"],
      [messages.nav.settings, "/settings"],
      [messages.nav.faq, "/faq"],
    ]);
    // The FAQ is at the foot of the menu, the item right above signing out.
    const signOutItem = screen.getByRole("button", { name: messages.nav.signOut }).closest("li");
    expect(signOutItem?.previousElementSibling?.contains(screen.getByRole("link", { name: messages.nav.faq }))).toBe(true);
  });

  it("shows the app's version under signing out, package.json's", async () => {
    renderMenu();
    const { version } = (await import("../../package.json")).default;
    const shown = screen.getByText(messages.appVersion(version));
    const signOutList = screen.getByRole("button", { name: messages.nav.signOut }).closest("ul");
    expect(signOutList?.nextElementSibling).toBe(shown);
  });

  it("signs this browser out, and the sign-in page replaces the pages", async () => {
    answerApi(() => new Response(null, { status: 204 }));
    renderMenu();
    const signedOut = renderHook(() => useSignedOut());
    fireEvent.click(screen.getByRole("button", { name: messages.nav.signOut }));

    await expect.poll(() => (signedOut.rerender(), signedOut.result.current)).toBe(true);
    const [request] = sentRequests;
    expect(request?.method).toBe("DELETE");
    expect(new URL(request?.url ?? "").pathname).toBe("/session");
  });
});
