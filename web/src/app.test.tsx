import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { describe, expect, it } from "vitest";

import { SignedIn } from "@/app";
import { messages as en } from "@/messages";
import { user } from "@/test/user";
import { answerApi, json } from "@/test/fake-api";

describe("the app's session", () => {
  it("shows the sign-in page on a refused session, with nothing read before kept, and the pages once signed in", async () => {
    let signedIn = false;
    answerApi((request) => {
      const path = new URL(request.url).pathname;
      if (path === "/session") {
        signedIn = true;
        return new Response(null, { status: 204 });
      }
      if (!signedIn) return json({ detail: "sign-in required" }, 401);
      if (path === "/me") return json(user());
      if (path === "/onboarding") return json({ step: null });
      return json({ detail: "not found" }, 404);
    });
    const client = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } });
    client.setQueryData(["profile"], { identity: "read with an earlier session" });
    render(
      <QueryClientProvider client={client}>
        <MemoryRouter initialEntries={["/settings"]}>
          <SignedIn />
        </MemoryRouter>
      </QueryClientProvider>,
    );

    expect(await screen.findByRole("heading", { name: en.signIn.title })).toBeTruthy();
    expect(client.getQueryData(["profile"])).toBeUndefined();

    fireEvent.change(screen.getByLabelText(en.signIn.password), { target: { value: "the app's password" } });
    fireEvent.click(screen.getByRole("button", { name: en.signIn.signIn }));
    expect(await screen.findByRole("button", { name: en.nav.signOut })).toBeTruthy();
    expect(screen.queryByRole("heading", { name: en.signIn.title })).toBeNull();
  });
});
