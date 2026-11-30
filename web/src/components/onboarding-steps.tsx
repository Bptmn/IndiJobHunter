/**
 * The onboarding's five steps: the first four run on the pages themselves (the profile, the search
 * criteria, the keywords, the sources) while `?onboarding=1` is in the address, the first one also
 * before the profile exists; the last, the first run, on the onboarding's own page. This banner, at
 * the top and at the foot of each step, says which step it is, goes back to the previous one (on
 * the left), and leads to the next (on the right) once the page saved what changed (`onNext`,
 * which stays on the page when a field is wrong). Going back saves first too (`saveBeforeBack`): a
 * text typed and not saved yet is still there when the user comes back to the step. On the last
 * step, the right starts the first run, or leaves it for later (`onLater`).
 */
import { ArrowLeft, ArrowRight, Play } from "lucide-react";
import { useEffect } from "react";
import { useNavigate } from "react-router";

import { Button } from "@/components/ui/button";
import { useMessages } from "@/i18n";
import { MAX_KEYWORDS } from "@/lib/caps";

const STEPS = {
  profile: { number: 1, back: null },
  criteria: { number: 2, back: "/profile?onboarding=1" },
  keywords: { number: 3, back: "/criteria?onboarding=1" },
  sources: { number: 4, back: "/keywords?onboarding=1" },
  firstRun: { number: 5, back: "/sources?onboarding=1" },
} as const;

const STEP_COUNT = Object.keys(STEPS).length;

type OnboardingPage = keyof typeof STEPS;

export function OnboardingSteps({
  page,
  busy = false,
  onNext,
  onLater,
  saveBeforeBack,
}: {
  page: OnboardingPage;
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
  // Not a region: the banner shows at the step's top and at its foot, and two regions would share
  // one name.
  return (
    <div className="flex flex-col gap-4 rounded-4xl bg-brand-soft p-5">
      <div className="flex flex-col gap-1">
        <p className="font-semibold">
          {text.step(step.number, STEP_COUNT)} · {title}
        </p>
        <p className="text-muted-foreground">{intro}</p>
      </div>
      <div className="flex flex-wrap items-center justify-between gap-2">
        {step.back ? (
          <Button
            size="lg"
            variant="outline"
            onClick={async () => {
              if (!saveBeforeBack || (await saveBeforeBack())) navigate(step.back);
            }}
          >
            <ArrowLeft aria-hidden />
            {text.back}
          </Button>
        ) : (
          <span aria-hidden />
        )}
        {page === "firstRun" ? (
          <div className="flex flex-wrap items-center gap-2">
            <Button size="lg" variant="secondary" onClick={onLater}>
              {text.later}
            </Button>
            <Button size="lg" disabled={busy} onClick={onNext}>
              <Play aria-hidden />
              {text.startFirstRun}
            </Button>
          </div>
        ) : (
          <Button size="lg" disabled={busy} onClick={onNext}>
            {text.next}
            <ArrowRight aria-hidden />
          </Button>
        )}
      </div>
    </div>
  );
}
