/**
 * The page the app shows without a session: the app's password, INDIJOBHUNTER_APP_PASSWORD in the
 * app's .env (./start.sh generates it) or its host's variables. Accepted, the API keeps the
 * browser signed in for 30 days (lib/session.ts).
 */
import { LogIn } from "lucide-react";
import { useState, type FormEvent } from "react";

import { ApiError } from "@/api/client";
import { AppLogo } from "@/components/app-logo";
import { fieldClasses } from "@/components/form";
import { LanguageSwitch } from "@/components/language-switch";
import { Button } from "@/components/ui/button";
import { useMessages } from "@/i18n";
import { useSignIn } from "@/lib/queries";
import { cn } from "@/lib/utils";

/** What the page says went wrong, from the API's refusal. */
function problemOf(error: Error): "wrongPassword" | "tooManyAttempts" | "failed" {
  if (error instanceof ApiError && error.status === 401) return "wrongPassword";
  if (error instanceof ApiError && error.status === 429) return "tooManyAttempts";
  return "failed";
}

export function SignInPage() {
  const messages = useMessages();
  const text = messages.signIn;
  const [password, setPassword] = useState("");
  const signIn = useSignIn();

  const submit = (event: FormEvent) => {
    event.preventDefault();
    signIn.mutate(password);
  };

  return (
    <main className="flex min-h-svh items-center justify-center bg-background px-4 py-8">
      <div className="flex w-full max-w-md flex-col gap-6">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <p className="flex items-center gap-3 text-lg font-bold tracking-tight">
            <AppLogo />
            {messages.appName}
          </p>
          <LanguageSwitch />
        </div>
        <section className="flex flex-col gap-6 rounded-4xl bg-card p-6 md:p-8">
          <header className="flex flex-col gap-2">
            <h1 className="text-[28px] leading-tight font-bold tracking-[-0.03em]">{text.title}</h1>
            <p className="text-muted-foreground">{text.intro}</p>
          </header>
          <form onSubmit={submit} className="flex flex-col gap-3">
            <label htmlFor="password" className="text-sm font-semibold">
              {text.password}
            </label>
            <input
              id="password"
              type="password"
              required
              autoComplete="current-password"
              value={password}
              onChange={(event) => setPassword(event.target.value)}
              className={cn(fieldClasses, "h-12")}
            />
            {signIn.error && (
              <p role="alert" className="text-sm text-destructive">
                {text[problemOf(signIn.error)]}
              </p>
            )}
            <Button type="submit" size="lg" disabled={signIn.isPending}>
              <LogIn aria-hidden />
              {signIn.isPending ? text.signingIn : text.signIn}
            </Button>
          </form>
        </section>
      </div>
    </main>
  );
}
