import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, renderHook, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { describe, expect, it } from "vitest";

import { AppSidebar } from "@/components/app-sidebar";
import { SidebarProvider } from "@/components/ui/sidebar";
import { TooltipProvider } from "@/components/ui/tooltip";
import { en as messages } from "@/i18n/en";
import { useSignedOut } from "@/lib/session";
import { answerApi, json, sentRequests } from "@/test/fake-api";
import { user } from "@/test/user";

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

  it("shows the app's version under signing out, the API's", async () => {
    answerApi((request) =>
      new URL(request.url).pathname === "/me"
        ? Response.json({ language: "en", time_zone: "Europe/Paris", version: "9.8.7" })
        : new Response(null, { status: 404 }),
    );
    renderMenu();
    const shown = await screen.findByText(messages.appVersion("9.8.7"));
    const signOutList = screen.getByRole("button", { name: messages.nav.signOut }).closest("ul");
    expect(signOutList?.nextElementSibling).toBe(shown);
  });

  it("offers no signing out on a demo, which anyone opens without signing in", async () => {
    answerApi(() => json(user({ version: "9.8.7", demo: true })));
    renderMenu();
    await screen.findByText(messages.appVersion("9.8.7"));
    expect(screen.queryByRole("button", { name: messages.nav.signOut })).toBeNull();
  });

  it("signs this browser out, and the sign-in page replaces the pages", async () => {
    answerApi(() => new Response(null, { status: 204 }));
    renderMenu();
    const signedOut = renderHook(() => useSignedOut());
    fireEvent.click(screen.getByRole("button", { name: messages.nav.signOut }));

    await expect.poll(() => (signedOut.rerender(), signedOut.result.current)).toBe(true);
    // The menu also asked for the version (`GET /me`): the sign-out is the one DELETE.
    const deletes = sentRequests.filter((request) => request.method === "DELETE");
    expect(deletes.map((request) => new URL(request.url).pathname)).toEqual(["/session"]);
  });
});
