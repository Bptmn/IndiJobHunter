/**
 * The first visit, before the profile exists: a profile of one's own in four steps (the LinkedIn
 * profile, checked, or the same fields filled by hand; then the search criteria, the keywords and
 * the sources pages as steps 2 to 4), then the first run, step 5, here: how far back it reads,
 * the daily run offered, then start it. Once the first step saved the profile, the keywords are
 * asked for in the background, ready when their step comes.
 */
import { PencilLine } from "lucide-react";
import { useEffect, useState } from "react";
import { Navigate, useNavigate, useSearchParams } from "react-router";
import { useQueryClient } from "@tanstack/react-query";

import { ApiError, type Schemas } from "@/api/client";
import { FirstRunDailyRun, FirstRunWindow } from "@/components/first-run-fields";
import { FormSection } from "@/components/form";
import { forgetKeptState, useKeptState } from "@/hooks/use-kept-state";
import { IdentityFields } from "@/components/identity-fields";
import { isBlankExperience } from "@/lib/experiences";
import { LinkedinImport } from "@/components/linkedin-import";
import { OnboardingSteps } from "@/components/onboarding-steps";
import { Page } from "@/components/page";
import { ProfileLoadFailed } from "@/components/profile-gate";
import { StartRunError } from "@/components/start-run-error";
import { Button } from "@/components/ui/button";
import { messages } from "@/messages";
import { DEFAULT_LOOKBACK_DAYS } from "@/lib/caps";
import { useExplainIfDemo } from "@/lib/demo-unavailable";
import { errorText } from "@/lib/error-text";
import { rememberCriteriaGuessed } from "@/lib/guessed-criteria";
import { withImported } from "@/lib/imported-identity";
import { showFirstInvalidField } from "@/lib/first-invalid-field";
import { errorsAt } from "@/lib/issues";
import { ONBOARDING_STEP_ADDRESSES } from "@/lib/onboarding";
import { browserCountry, WORLDWIDE } from "@/lib/places";
import {
  useEndOnboarding,
  useOnboarding,
  useProfile,
  useProposeKeywordsAhead,
  useStartOwnProfile,
  useStartRun,
} from "@/lib/queries";

type Identity = Schemas["Profile"]["identity"];

// "Who you are", which an analysis of the LinkedIn profile brings to the top of the screen.
const IDENTITY_ID = "who-you-are";
// Where the first step keeps what the user and the LinkedIn analysis filled in until the profile
// is saved: leaving the step (the browser's back) and opening it again loses none of it.
const DRAFT = ["onboarding-draft"] as const;
const NO_CV_LISTS: { education: string[]; certifications: string[] } = { education: [], certifications: [] };

export function OnboardingPage() {
  const [params] = useSearchParams();
  const firstRunAsked = params.get("step") === "first-run";
  const profile = useProfile();
  // Where the onboarding stands: null once it ended (undefined when it could not be read).
  const kept = useOnboarding().data?.step;
  const startOwn = useStartOwnProfile();
  if (profile.isPending) return <Page title={messages.pages.onboarding}>{null}</Page>;
  // A failed request with nothing loaded is not a missing profile (null).
  if (profile.data === undefined && profile.isError) return <ProfileLoadFailed title={messages.pages.onboarding} onRetry={() => void profile.refetch()} />;
  // A profile exists: the last step, the first run, is here; any other opens the step kept (the
  // first, the Profile page), never moving it back. Not while the profile is being created here,
  // whose answer leads to the next step itself. Once the onboarding ended, or when where it stands
  // could not be read, the inbox.
  if (!profile.data || !startOwn.isIdle) return <OwnProfileForm start={startOwn} />;
  if (firstRunAsked && kept !== null) return <FirstRunStep />;
  if (kept === "profile") return <Navigate to="/profile?onboarding=1" replace />;
  if (kept) return <Navigate to={ONBOARDING_STEP_ADDRESSES[kept]} replace />;
  return <Navigate to="/offers" replace />;
}

function OwnProfileForm({ start }: { start: ReturnType<typeof useStartOwnProfile> }) {
  const text = messages.onboarding;
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const proposeKeywordsAhead = useProposeKeywordsAhead();
  const [identity, setIdentity] = useKeptState<Identity>([...DRAFT, "identity"], {
    name: "",
    title: "",
    summary: "",
    skills: [],
    experiences: [],
    languages: ["fr", "en"],
  });
  const [imported, setImported] = useKeptState([...DRAFT, "imported"], false);
  // The country the LinkedIn profile is located in, once it is analysed: where the user lives.
  const [importedCountry, setImportedCountry] = useKeptState<string | null>([...DRAFT, "country"], null);
  // The missions the LinkedIn profile points to and those it suggests avoiding: the next step
  // shows them, for the user to correct.
  const [guessed, setGuessed] = useKeptState([...DRAFT, "guessed"], { looking_for: "", avoid: "" });
  // The education and certifications the LinkedIn profile lists, for the CVs: saved with the
  // profile, shown on the Profile page.
  const [cvLists, setCvLists] = useKeptState([...DRAFT, "cv"], NO_CV_LISTS);
  // The fields show once the LinkedIn profile is analysed, or when the user fills them by hand.
  const [filling, setFilling] = useKeptState([...DRAFT, "filling"], false);
  // Each analysis brings "Who you are" to the top of the screen, for the user to check it.
  const [analyses, setAnalyses] = useState(0);
  useEffect(() => {
    if (analyses > 0) document.getElementById(IDENTITY_ID)?.scrollIntoView({ behavior: "smooth", block: "start" });
  }, [analyses]);
  const issues = start.error instanceof ApiError ? start.error.issues : [];
  const errors = (field: keyof Identity) => errorsAt(issues, `identity.${field}`);

  // The country the user lives in and the offers' location start at the country the LinkedIn
  // profile is located in, else at the country of the browser's language, shown and changed on the
  // next step, the search criteria. Without either, the offers are searched everywhere and the
  // residence starts at France, the country of most sources.
  const next = () => {
    setFilling(true); // a field the API refuses must be on screen
    const experiences = (identity.experiences ?? []).filter((experience) => !isBlankExperience(experience));
    const country = importedCountry ?? browserCountry();
    start.mutate(
      { identity: { ...identity, experiences }, countries: [country ?? WORLDWIDE], residence_country: country ?? "FR", ...guessed, cv: { email: "", phone: "", location: "", ...cvLists } },
      {
        onSuccess: () => {
          void proposeKeywordsAhead(guessed);
          rememberCriteriaGuessed(guessed.looking_for !== "" || guessed.avoid !== "");
          forgetKeptState(queryClient, DRAFT); // saved with the profile now
          navigate("/criteria?onboarding=1");
        },
        onError: showFirstInvalidField,
      },
    );
  };

  const steps = (position: "top" | "bottom") =>
    <OnboardingSteps page="profile" position={position} busy={start.isPending} onNext={next} />;

  return (
    <Page title={text.title}>
      <div className="flex max-w-3xl flex-col gap-5">
        <p className="text-muted-foreground">{text.intro}</p>
        {steps("top")}
        {start.isError && issues.length === 0 && (
          <p role="alert" className="text-sm text-destructive">
            {errorText(start.error, text.startFailed)}
          </p>
        )}
        <FormSection title={messages.linkedinImport.title}>
          <LinkedinImport
            lookingFor=""
            onImported={(read) => {
              setIdentity((current) => withImported(current, read.identity));
              setImportedCountry(read.residence_country ?? null);
              setGuessed({ looking_for: read.looking_for ?? "", avoid: read.avoid ?? "" });
              setCvLists({ education: read.education, certifications: read.certifications });
              setImported(true);
              setFilling(true);
              setAnalyses((count) => count + 1);
            }}
          />
          {!filling && (
            <Button type="button" variant="outline" className="self-start" onClick={() => setFilling(true)}>
              <PencilLine aria-hidden />
              {text.fillByHand}
            </Button>
          )}
        </FormSection>
        {filling && (
          <div id={IDENTITY_ID} className="scroll-mt-4">
            <FormSection title={messages.profile.identity.title} description={messages.profile.identity.description}>
              {imported && (
                <p role="status" className="text-sm font-medium text-brand">
                  {text.imported}
                </p>
              )}
              <IdentityFields identity={identity} onChange={(patch) => setIdentity({ ...identity, ...patch })} errors={errors} />
            </FormSection>
          </div>
        )}
        {steps("bottom")}
      </div>
    </Page>
  );
}

function FirstRunStep() {
  const text = messages.onboarding;
  const navigate = useNavigate();
  const startRun = useStartRun();
  // How far back the first run reads: the last day, as every later run reads a site with nothing
  // read yet, unless the user chooses more, a week at most. This run's own: never a setting.
  const [days, setDays] = useState(DEFAULT_LOOKBACK_DAYS);
  // The onboarding ends once the first run starts, or is left for later: no page leads back to it,
  // a later visit to the Search criteria has nothing guessed to point at, and the Keywords page
  // starts without the onboarding's suggestions. Not before: going back a step keeps them.
  const endOnboarding = useEndOnboarding();
  const leave = () => {
    rememberCriteriaGuessed(false);
    endOnboarding();
    navigate("/offers");
  };
  const explainIfDemo = useExplainIfDemo();
  const start = () => explainIfDemo("run") || startRun.mutate({ lookback_days: days }, { onSuccess: leave });
  const steps = (position: "top" | "bottom") =>
    <OnboardingSteps page="firstRun" position={position} busy={startRun.isPending} onNext={start} onLater={leave} />;
  return (
    <Page title={text.readyTitle}>
      <div className="flex max-w-3xl flex-col gap-5">
        {steps("top")}
        <FirstRunWindow days={days} onChange={setDays} />
        <FirstRunDailyRun />
        {startRun.isError && <StartRunError error={startRun.error} />}
        {steps("bottom")}
      </div>
    </Page>
  );
}
