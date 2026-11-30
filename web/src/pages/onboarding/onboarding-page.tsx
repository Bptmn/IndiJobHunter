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
import { CostNote } from "@/components/cost-note";
import { DailyRunSection } from "@/components/daily-run-section";
import { FormSection, LabelledSlider } from "@/components/form";
import { useAutoSave } from "@/hooks/use-auto-save";
import { forgetKeptState, useKeptState } from "@/hooks/use-kept-state";
import { IdentityFields } from "@/components/identity-fields";
import { LinkedinImport } from "@/components/linkedin-import";
import { OnboardingSteps } from "@/components/onboarding-steps";
import { Page } from "@/components/page";
import { ProfileLoadFailed } from "@/components/profile-gate";
import { StartRunError } from "@/components/start-run-error";
import { Button } from "@/components/ui/button";
import { useMessages } from "@/i18n";
import { DEFAULT_LOOKBACK_DAYS, MAX_LOOKBACK_DAYS } from "@/lib/caps";
import { errorText } from "@/lib/error-text";
import { rememberCriteriaGuessed } from "@/lib/guessed-criteria";
import { withImported } from "@/lib/imported-identity";
import { showFirstInvalidField } from "@/lib/first-invalid-field";
import { errorsAt } from "@/lib/issues";
import { browserCountry, WORLDWIDE } from "@/lib/places";
import {
  useForgetKeywordsProposal,
  useProfile,
  useProposeKeywordsAhead,
  useSaveSettings,
  useSettings,
  useStartOwnProfile,
  useStartRun,
} from "@/lib/queries";

type Identity = Schemas["Profile"]["identity"];

// "Who you are", which an analysis of the LinkedIn profile brings to the top of the screen.
const IDENTITY_ID = "who-you-are";
// Where the first step keeps what the user and the LinkedIn analysis filled in until the profile
// is saved: leaving the step (the browser's back) and opening it again loses none of it.
const DRAFT = ["onboarding-draft"] as const;

export function OnboardingPage() {
  const messages = useMessages();
  const [params] = useSearchParams();
  const step = params.get("step");
  const profile = useProfile();
  const startOwn = useStartOwnProfile();
  if (profile.isPending) return <Page title={messages.pages.onboarding}>{null}</Page>;
  // A failed request with nothing loaded is not a missing profile (null).
  if (profile.data === undefined && profile.isError) return <ProfileLoadFailed title={messages.pages.onboarding} onRetry={() => void profile.refetch()} />;
  // A profile exists: only the last step, the first run, may remain. Not while the profile is being
  // created here, whose answer leads to the next step itself.
  const creating = !startOwn.isIdle;
  // Back to the first step once the profile exists: the Profile page, as a step.
  if (profile.data && step === "profile" && !creating) return <Navigate to="/profile?onboarding=1" replace />;
  if (profile.data && step !== "first-run" && !creating) return <Navigate to="/offers" replace />;
  if (step === "first-run" && profile.data) return <FirstRunStep />;
  return <OwnProfileForm start={startOwn} />;
}

function OwnProfileForm({ start }: { start: ReturnType<typeof useStartOwnProfile> }) {
  const messages = useMessages();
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
    const experiences = (identity.experiences ?? []).filter((line) => line.trim() !== "");
    const country = importedCountry ?? browserCountry();
    start.mutate(
      { identity: { ...identity, experiences }, countries: [country ?? WORLDWIDE], residence_country: country ?? "FR", ...guessed },
      {
        onSuccess: () => {
          proposeKeywordsAhead(guessed);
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
  const messages = useMessages();
  const text = messages.onboarding;
  const navigate = useNavigate();
  const startRun = useStartRun();
  // How far back the first run reads: the last day, as every later run reads a site with nothing
  // read yet, unless the user chooses more, a week at most. This run's own: never a setting.
  const [days, setDays] = useState(DEFAULT_LOOKBACK_DAYS);
  // The onboarding ends once the first run starts, or is left for later: a later visit to the Search
  // criteria has nothing guessed to point at, and the Keywords page starts without the onboarding's
  // suggestions. Not before: going back a step keeps them.
  const forgetKeywordsProposal = useForgetKeywordsProposal();
  const endOnboarding = () => {
    rememberCriteriaGuessed(false);
    forgetKeywordsProposal();
    navigate("/offers");
  };
  const start = () => startRun.mutate({ lookback_days: days }, { onSuccess: endOnboarding });
  const steps = (position: "top" | "bottom") =>
    <OnboardingSteps page="firstRun" position={position} busy={startRun.isPending} onNext={start} onLater={endOnboarding} />;
  return (
    <Page title={text.readyTitle}>
      <div className="flex max-w-3xl flex-col gap-5">
        {steps("top")}
        <FormSection title={text.firstRunWindow}>
          <LabelledSlider
            id="first-run-days"
            label={text.firstRunDays}
            hint={text.firstRunDaysHint}
            min={1}
            max={MAX_LOOKBACK_DAYS}
            slider={{ value: days, onChange: setDays, onCommit: setDays, field: { errors: [] } }}
            valueText={messages.shownOffers.days}
          />
          <CostNote text={messages.costNote.firstRun} />
        </FormSection>
        <FirstRunDailyRun />
        {startRun.isError && <StartRunError error={startRun.error} />}
        {steps("bottom")}
      </div>
    </Page>
  );
}

/** The daily run, offered with the first run: a setting, saved at once as on the Settings page. */
function FirstRunDailyRun() {
  const saved = useSettings();
  // Without the settings, the step goes on without it: the Settings page offers it too.
  if (!saved.data) return null;
  // Once more when the browser's time zone is saved, as the form keeps the settings it started from.
  return <FirstRunDailyRunForm key={saved.data.time_zone ? "time zone saved" : "no time zone"} saved={saved.data} />;
}

function FirstRunDailyRunForm({ saved }: { saved: Schemas["Settings"] }) {
  const save = useSaveSettings();
  const form = useAutoSave({ saved, save: (_settings, changes) => save.mutateAsync(changes) });
  return <DailyRunSection form={form} note={useMessages().onboarding.dailyRunNote} />;
}
