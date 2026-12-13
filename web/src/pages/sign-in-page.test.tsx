import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, renderHook, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { messages as en } from "@/messages";
import { reportSignedOut, useSignedOut } from "@/lib/session";
import { SignInPage } from "@/pages/sign-in-page";
import { answerApi, json, sentRequests } from "@/test/fake-api";

function signInWith(password: string) {
  const client = new QueryClient({ defaultOptions: { mutations: { retry: false } } });
  render(
    <QueryClientProvider client={client}>
      <SignInPage />
    </QueryClientProvider>,
  );
  fireEvent.change(screen.getByLabelText(en.signIn.password), { target: { value: password } });
  fireEvent.click(screen.getByRole("button", { name: en.signIn.signIn }));
}

describe("the sign-in page", () => {
  it("sends the app's password, and brings the pages back once the API accepts it", async () => {
    reportSignedOut();
    const signedOut = renderHook(() => useSignedOut());
    answerApi(() => new Response(null, { status: 204 }));
    signInWith("a password of the app");

    await screen.findByRole("button", { name: en.signIn.signIn });
    await expect.poll(() => sentRequests.length).toBe(1);
    const [request] = sentRequests;
    expect(request?.method).toBe("POST");
    expect(new URL(request?.url ?? "").pathname).toBe("/session");
    expect(await request?.json()).toEqual({ password: "a password of the app" });
    await expect.poll(() => (signedOut.rerender(), signedOut.result.current)).toBe(false);
  });

  it("says when the password is not the app's", async () => {
    answerApi(() => json({ detail: "wrong password" }, 401));
    signInWith("not the password");
    expect((await screen.findByRole("alert")).textContent).toBe(en.signIn.wrongPassword);
  });

  it("says to wait after too many attempts", async () => {
    answerApi(() => json({ detail: "too many sign-in attempts" }, 429));
    signInWith("one more guess");
    expect((await screen.findByRole("alert")).textContent).toBe(en.signIn.tooManyAttempts);
  });

  it("says when signing in failed for another reason", async () => {
    answerApi(() => json({ detail: "boom" }, 500));
    signInWith("the password");
    expect((await screen.findByRole("alert")).textContent).toBe(en.signIn.failed);
  });
});
