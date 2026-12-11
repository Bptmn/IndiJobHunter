import { QueryClient, QueryClientProvider, useQueryClient } from "@tanstack/react-query";
import { useEffect } from "react";
import { BrowserRouter, Navigate, Route, Routes } from "react-router";

import { ApiError } from "@/api/client";
import { AppShell } from "@/components/app-shell";
import { OnboardingGate } from "@/components/onboarding-gate";
import { useOnboarding, useUser } from "@/lib/queries";
import { useSignedOut } from "@/lib/session";
import { CriteriaPage } from "@/pages/criteria/criteria-page";
import { FaqPage } from "@/pages/faq-page";
import { HistoryPage } from "@/pages/history-page";
import { KeywordsPage } from "@/pages/keywords/keywords-page";
import { OffersPage } from "@/pages/offers/offers-page";
import { OnboardingPage } from "@/pages/onboarding/onboarding-page";
import { ProfilePage } from "@/pages/profile/profile-page";
import { SettingsPage } from "@/pages/settings/settings-page";
import { SourcesPage } from "@/pages/sources/sources-page";
import { SignInPage } from "@/pages/sign-in-page";

const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      // A refusal (4xx: signed out, not found, limit reached) does not change on a second try.
      retry: (failureCount, error) => failureCount < 1 && !(error instanceof ApiError && error.status < 500),
    },
  },
});

export function App() {
  return (
    <QueryClientProvider client={queryClient}>
      <BrowserRouter>
        <SignedIn />
      </BrowserRouter>
    </QueryClientProvider>
  );
}

/** Every page needs the app's session; without one, the sign-in page. */
export function SignedIn() {
  const signedOut = useSignedOut();
  const queryClient = useQueryClient();
  // Whatever ended the session, nothing read with it stays in the browser.
  useEffect(() => {
    if (signedOut) queryClient.clear();
  }, [signedOut, queryClient]);
  return signedOut ? <SignInPage /> : <Pages />;
}

/** The pages, once the API answered whether the session holds (a refusal shows the sign-in page)
 * and where the onboarding stands, which keeps the user on its step until it ends. */
function Pages() {
  const user = useUser();
  const onboarding = useOnboarding();
  if (user.isPending || onboarding.isPending) return null;
  return (
    <OnboardingGate>
      <Routes>
        <Route element={<AppShell />}>
          <Route index element={<Navigate to="/offers" replace />} />
          <Route path="offers" element={<OffersPage />} />
          <Route path="history" element={<HistoryPage />} />
          <Route path="profile" element={<ProfilePage />} />
          <Route path="keywords" element={<KeywordsPage />} />
          <Route path="criteria" element={<CriteriaPage />} />
          <Route path="sources" element={<SourcesPage />} />
          <Route path="settings" element={<SettingsPage />} />
          <Route path="faq" element={<FaqPage />} />
          <Route path="onboarding" element={<OnboardingPage />} />
          <Route path="*" element={<Navigate to="/offers" replace />} />
        </Route>
      </Routes>
    </OnboardingGate>
  );
}
