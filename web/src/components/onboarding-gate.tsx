/**
 * Keeps the user on the onboarding until it ends: while the API keeps a step (`useOnboarding`), a
 * page outside the onboarding (a reload of the inbox, the menu, an address typed) opens the step
 * the user is on instead. A step's own page keeps the step it shows (`OnboardingSteps`), so the
 * browser's back to an earlier step is that step's. Once the onboarding ended, an address of one
 * of its steps (the browser's back from the inbox) opens the page itself, outside the onboarding.
 */
import { useQueryClient } from "@tanstack/react-query";
import type { ReactNode } from "react";
import { Navigate, useLocation } from "react-router";

import { ONBOARDING_STEP_ADDRESSES, onboardingStepAt } from "@/lib/onboarding";
import { onboardingStepNow, useOnboarding } from "@/lib/queries";

export function OnboardingGate({ children }: { children: ReactNode }) {
  // Followed for its changes; the step itself is read from the cache now, as a step changed just
  // before a navigation reaches the screens only a moment after it.
  useOnboarding();
  const step = onboardingStepNow(useQueryClient());
  const { pathname, search } = useLocation();
  const here = onboardingStepAt(pathname, search);
  // Not read (a failed request): the pages show as they are.
  if (step === undefined) return children;
  if (step !== null && here === null) return <Navigate to={ONBOARDING_STEP_ADDRESSES[step]} replace />;
  if (step === null && here !== null && pathname !== "/onboarding") return <Navigate to={pathname} replace />;
  return children;
}
