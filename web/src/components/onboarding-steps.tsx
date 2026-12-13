/**
 * The onboarding's five steps: the first four run on the pages themselves (the profile, the search
 * criteria, the keywords, the sources) while `?onboarding=1` is in the address, the first one also
 * before the profile exists; the last, the first run, on the onboarding's own page. This banner
 * says which step it is, at the top and at the foot of each step. At the top it says what to do
 * there and goes back to the previous step: going back saves first (`saveBeforeBack`), so a text
 * typed and not saved yet is still there when the user comes back. At the foot, once the user has
 * gone through the page, it leads to the next step on the right, once the page saved what changed
 * (`onNext`, which stays on the page when a field is wrong); on the last step, it starts the first
 * run, or leaves it for later (`onLater`). The banner at the top keeps the step it shows as the one
 * the user is on, so a reload or another page brings them back to it (`OnboardingGate`).
 */
import { ArrowLeft, ArrowRight, Play } from "lucide-react";
import { useQueryClient } from "@tanstack/react-query";
import { useEffect } from "react";
import { useNavigate } from "react-router";

import { Button } from "@/components/ui/button";
import { useMessages } from "@/i18n";
import { MAX_KEYWORDS } from "@/lib/caps";
import { onboardingStepNow, useKeepOnboardingStep, type OnboardingStep } from "@/lib/queries";

const STEPS = {
  profile: { number: 1, back: null, kept: "profile" },
  criteria: { number: 2, back: "/profile?onboarding=1", kept: "criteria" },
  keywords: { number: 3, back: "/criteria?onboarding=1", kept: "keywords" },
  sources: { number: 4, back: "/keywords?onboarding=1", kept: "sources" },
  firstRun: { number: 5, back: "/sources?onboarding=1", kept: "first_run" },
} as const satisfies Record<string, { number: number; back: string | null; kept: OnboardingStep }>;

const STEP_COUNT = Object.keys(STEPS).length;

type OnboardingPage = keyof typeof STEPS;

export function OnboardingSteps({
  page,
  position,
  busy = false,
  onNext,
  onLater,
  saveBeforeBack,
}: {
  page: OnboardingPage;
  /** The top's banner says what to do and goes back; the foot's goes on. */
  position: "top" | "bottom";
  busy?: boolean;
  onNext: () => void;
  /** The last step's "Later": ends the onboarding without a run. */
  onLater?: () => void;
  /** Saves what the step holds; true once saved (false keeps the user on the step). */
  saveBeforeBack?: () => Promise<boolean>;
}) {
  const messages = useMessages();
  const text = messages.onboarding;
  const navigate = useNavigate();
  const step = STEPS[page];
  // A step reached from the banner at the foot of the previous one starts at its top.
  useEffect(() => {
    window.scrollTo({ top: 0 });
  }, []);
  // The step the user opened is the one they come back to, however they reached it (the banners,
  // the browser's back or forward). Before the profile exists, the API already says its step;
  // once the onboarding ended, no step comes back.
  const queryClient = useQueryClient();
  const keepStep = useKeepOnboardingStep();
  useEffect(() => {
    const current = onboardingStepNow(queryClient);
    if (position === "top" && current && current !== step.kept) keepStep(step.kept);
  }, [position, queryClient, keepStep, step.kept]);
  const title = {
    profile: text.profileStep,
    criteria: text.criteriaStep,
    keywords: text.keywordsStep,
    sources: text.sourcesStep,
    firstRun: text.firstRunStep,
  }[page];
  const intro = {
    profile: text.profileIntro,
    criteria: text.criteriaIntro,
    keywords: text.keywordsIntro(MAX_KEYWORDS),
    sources: text.sourcesIntro,
    firstRun: text.firstRunIntro,
  }[page];
  const heading = (
    <p className="font-semibold">
      {text.step(step.number, STEP_COUNT)} · {title}
    </p>
  );
  // Not a region: the banner shows at the step's top and at its foot, and two regions would share
  // one name.
  if (position === "bottom")
    return (
      <div className="flex flex-wrap items-center justify-between gap-4 rounded-4xl bg-brand-soft p-5">
        {heading}
        {page === "firstRun" ? (
          <div className="ml-auto flex flex-wrap items-center gap-2">
            <Button size="lg" variant="secondary" onClick={onLater}>
              {text.later}
            </Button>
            <Button size="lg" disabled={busy} onClick={onNext}>
              <Play aria-hidden />
              {text.startFirstRun}
            </Button>
          </div>
        ) : (
          <Button size="lg" className="ml-auto" disabled={busy} onClick={onNext}>
            {text.next}
            <ArrowRight aria-hidden />
          </Button>
        )}
      </div>
    );
  return (
    <div className="flex flex-col gap-4 rounded-4xl bg-brand-soft p-5">
      <div className="flex flex-col gap-1">
        {heading}
        <p className="text-muted-foreground">{intro}</p>
      </div>
      {step.back && (
        <Button
          size="lg"
          variant="outline"
          className="self-start"
          onClick={async () => {
            if (!saveBeforeBack || (await saveBeforeBack())) navigate(step.back);
          }}
        >
          <ArrowLeft aria-hidden />
          {text.back}
        </Button>
      )}
    </div>
  );
}
