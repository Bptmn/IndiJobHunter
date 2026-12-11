/**
 * The onboarding's steps and the address of each: the first four on the pages themselves with
 * `?onboarding=1` (the profile, before it exists the onboarding's own page), the last, the first
 * run, on the onboarding's page. The step the user is on is kept by the API (`useOnboarding`).
 */
import type { OnboardingStep } from "@/lib/queries";

export const ONBOARDING_STEPS: readonly OnboardingStep[] = ["profile", "criteria", "keywords", "sources", "first_run"];

/** Where each step is shown. The profile's step opens on the onboarding's page, which leads to the
 * Profile page once the profile exists. */
export const ONBOARDING_STEP_ADDRESSES: Record<OnboardingStep, string> = {
  profile: "/onboarding",
  criteria: "/criteria?onboarding=1",
  keywords: "/keywords?onboarding=1",
  sources: "/sources?onboarding=1",
  first_run: "/onboarding?step=first-run",
};

const PAGES_AS_STEPS: Record<string, OnboardingStep> = {
  "/profile": "profile",
  "/criteria": "criteria",
  "/keywords": "keywords",
  "/sources": "sources",
};

/** The step an address shows, or null for a page outside the onboarding. */
export function onboardingStepAt(pathname: string, search: string): OnboardingStep | null {
  const params = new URLSearchParams(search);
  if (pathname === "/onboarding") return params.get("step") === "first-run" ? "first_run" : "profile";
  if (params.get("onboarding") !== "1") return null;
  return PAGES_AS_STEPS[pathname] ?? null;
}
