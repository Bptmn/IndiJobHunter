import { useSearchParams } from "react-router";

/** Whether the page is shown as a step of the onboarding (`?onboarding=1` in the address). */
export function useIsOnboarding(): boolean {
  const [params] = useSearchParams();
  return params.get("onboarding") === "1";
}
