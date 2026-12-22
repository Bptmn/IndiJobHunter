/**
 * The API data the screens use, through TanStack Query: what is read is cached and refreshed,
 * what is written refreshes what it changes.
 */
import { keepPreviousData, skipToken, useInfiniteQuery, useMutation, useMutationState, useQuery, useQueryClient, type InfiniteData, type QueryClient } from "@tanstack/react-query";
import { useCallback, useContext } from "react";

import { ApiError, api, expectNoContent, unwrap, type Schemas } from "@/api/client";
import { DemoUnavailableContext } from "@/lib/demo-unavailable";
import { fileAsBase64 } from "@/lib/file-as-base64";
import type { InboxFilters } from "@/lib/inbox-filters";
import { reportSignedIn, reportSignedOut } from "@/lib/session";
import { TRACKING_STATUSES, type DismissalReason, type InboxTab, type TrackingStatus } from "@/lib/tracking-status";

const keys = {
  inbox: ["inbox"] as const,
  // Apart from the inbox's key, whose pages the inbox's own updates rewrite: read again after a run
  // (`useRefreshAfterRun`) and each time the deletion's dialog opens.
  storedOffers: ["stored-offers"] as const,
  offer: (offerId: string) => ["offer", offerId] as const,
  lastRun: ["last-run"] as const,
  settings: ["settings"] as const,
  profile: ["profile"] as const,
  keywords: ["keywords"] as const,
  keywordsProposal: ["keywords-proposal"] as const,
  // What the profile said the user looks for and avoids when this tab last asked for keywords ahead.
  keywordsProposalReads: ["keywords-proposal-reads"] as const,
  onboarding: ["onboarding"] as const,
  runHistory: ["run-history"] as const,
  user: ["user"] as const,
  sources: ["sources"] as const,
  modelChoices: ["model-choices"] as const,
  cities: (query: string) => ["cities", query] as const,
  city: (cityId: number) => ["city", cityId] as const,
};

/**
 * A tab of the inbox: a status's current offers, or the archived offers of every status, a page at a
 * time (the API sends 50): `fetchNextPage` asks for the next one while the list holds more.
 */
/** The offers of a tab that pass the filters and hold the words of `search` (blank: every one). */
export function useInbox(tab: InboxTab, filters: InboxFilters, search: string) {
  return useInfiniteQuery({
    queryKey: [...keys.inbox, tab, filters, search],
    // Another status, filter or search keeps the list and the counts on screen until its own arrive.
    placeholderData: keepPreviousData,
    initialPageParam: 0,
    queryFn: ({ pageParam }) =>
      unwrap(
        api.GET("/offers", {
          params: {
            query: {
              tracking: tab === "archived" ? [...TRACKING_STATUSES] : [tab],
              archived: tab === "archived",
              period: filters.period ?? undefined,
              work_mode: filters.workModes,
              country: filters.countries,
              contract: filters.contracts,
              pay: filters.pay,
              duration: filters.durations,
              workload: filters.workloads,
              source: filters.sources,
              search: search || undefined,
              offset: pageParam,
            },
          },
        }),
      ),
    // The next page starts after the offers already loaded.
    getNextPageParam: (last, pages) => {
      const loaded = pages.reduce((sum, page) => sum + page.offers.length, 0);
      return last.offers.length > 0 && loaded < last.total ? loaded : undefined;
    },
  });
}

export function useOffer(offerId: string) {
  return useQuery({
    queryKey: keys.offer(offerId),
    queryFn: () => unwrap(api.GET("/offers/{offer_id}", { params: { path: { offer_id: offerId } } })),
  });
}

/** Record that the user opened an offer: the list stops marking it new at once. */
export function useMarkOpened() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (offerId: string) => expectNoContent(api.PUT("/offers/{offer_id}/opened", { params: { path: { offer_id: offerId } } })),
    onMutate: async (offerId) => {
      // An answer already on its way, read before the click, would bring the mark back.
      await queryClient.cancelQueries({ queryKey: keys.inbox });
      queryClient.setQueriesData<InfiniteData<Schemas["Inbox"]>>({ queryKey: keys.inbox }, (inbox) =>
        inbox
          ? {
              ...inbox,
              pages: inbox.pages.map((page) => ({
                ...page,
                offers: page.offers.map((offer) => (offer.offer_id === offerId ? { ...offer, is_new: false } : offer)),
              })),
            }
          : inbox,
      );
    },
    onSettled: () => queryClient.invalidateQueries({ queryKey: keys.inbox }),
  });
}

function putTracking(offerId: string, body: { status: TrackingStatus; reason: DismissalReason | null; note: string | null }) {
  return unwrap(api.PUT("/offers/{offer_id}/tracking", { params: { path: { offer_id: offerId } }, body }));
}

/** What a saved tracking changes in the cache: the offer's detail, and the inbox read again. */
function showSavedTracking(queryClient: QueryClient, offerId: string, tracking: Schemas["Tracking"]) {
  const before = queryClient.getQueryData<Schemas["OfferDetail"]>(keys.offer(offerId))?.tracking.status;
  queryClient.setQueryData<Schemas["OfferDetail"]>(keys.offer(offerId), (detail) =>
    detail ? { ...detail, tracking } : detail,
  );
  // An application is archived by hand, any other offer on its own: a status that becomes or stops
  // being Applied can move the offer in or out of the archive, which the offer says once read again.
  const archiveRuleChanged = before !== undefined && (before === "applied") !== (tracking.status === "applied");
  if (archiveRuleChanged) void queryClient.invalidateQueries({ queryKey: keys.offer(offerId) });
  // Read again in the background: the next offer opens at once, without waiting for every page
  // of the list to be read again, nor holding the next decision behind them.
  void queryClient.invalidateQueries({ queryKey: keys.inbox });
}

/** A decision on an offer: its status, the reason to dismiss it, and the note typed with it. */
export function useSaveTracking() {
  const queryClient = useQueryClient();
  return useMutation({
    // One save after the other, the note's and the archive's included: they arrive in the order asked.
    scope: { id: "tracking" },
    mutationFn: ({
      offerId,
      status,
      reason = null,
      note,
    }: {
      offerId: string;
      status: TrackingStatus;
      reason?: DismissalReason | null;
      note: string | null;
    }) => putTracking(offerId, { status, reason, note }),
    onSuccess: (tracking, { offerId }) => showSavedTracking(queryClient, offerId, tracking),
  });
}

/**
 * The note alone. The API replaces status, reason and note together, so the status and reason sent
 * are read when the save runs, not when it is asked: a note saved while a decision is still on its
 * way waits for it (the shared scope) and keeps the status it saved.
 */
export function useSaveNote() {
  const queryClient = useQueryClient();
  return useMutation({
    scope: { id: "tracking" },
    mutationFn: ({ offerId, note }: { offerId: string; note: string | null }) => {
      const saved = queryClient.getQueryData<Schemas["OfferDetail"]>(keys.offer(offerId))?.tracking;
      // The note is shown with its offer, read before: gone from the cache, there is no status to keep.
      if (!saved) return Promise.reject(new Error(`offer ${offerId} is not loaded`));
      return putTracking(offerId, { status: saved.status, reason: saved.reason ?? null, note });
    },
    onSuccess: (tracking, { offerId }) => showSavedTracking(queryClient, offerId, tracking),
  });
}

/** Show the draft of an application with its offer, as the API kept it (null: forgotten). */
const WRITE_APPLICATION_DRAFT = ["application-draft", "write"];

function showDraft(queryClient: QueryClient, offerId: string, draft: Schemas["ApplicationDraft"] | null) {
  queryClient.setQueryData<Schemas["OfferDetail"]>(keys.offer(offerId), (detail) => (detail ? { ...detail, application_draft: draft } : detail));
}

/** Have the AI write the draft of an application to an offer, following the user's note; the API
 * keeps it with the offer in place of the last one. */
export function useWriteApplicationDraft() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationKey: WRITE_APPLICATION_DRAFT,
    mutationFn: ({ offerId, note }: { offerId: string; note: string }) =>
      unwrap(api.POST("/offers/{offer_id}/application-draft", { params: { path: { offer_id: offerId } }, body: { note } })),
    onSuccess: (draft, { offerId }) => showDraft(queryClient, offerId, draft),
  });
}

/** Whether a draft is being written for this offer, asked for here or before the user left it:
 * the wait outlives the detail that asked, which a new offer opened replaces. */
export function useApplicationDraftWriting(offerId: string): boolean {
  const offers = useMutationState({
    filters: { mutationKey: WRITE_APPLICATION_DRAFT, status: "pending" },
    select: (mutation) => (mutation.state.variables as { offerId: string } | undefined)?.offerId,
  });
  return offers.includes(offerId);
}

/** Keep the draft as the user changed it; a blank text forgets it. */
export function useSaveApplicationDraft() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({ offerId, text }: { offerId: string; text: string }) =>
      unwrap(api.PUT("/offers/{offer_id}/application-draft", { params: { path: { offer_id: offerId } }, body: { text } })),
    onSuccess: (draft, { offerId }) => showDraft(queryClient, offerId, draft ?? null),
  });
}

const WRITE_TAILORED_CV = ["tailored-cv", "write"];

/** Show the CV tailored to an offer with its offer, as the API kept it (null: forgotten). */
function showCv(queryClient: QueryClient, offerId: string, cv: Schemas["TailoredCv"] | null) {
  queryClient.setQueryData<Schemas["OfferDetail"]>(keys.offer(offerId), (detail) => (detail ? { ...detail, tailored_cv: cv } : detail));
}

/** Have the AI write a CV tailored to an offer, following the user's note; the API keeps it with
 * the offer, on one page, in place of the last one, and answers what it left out for that. */
export function useWriteTailoredCv() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationKey: WRITE_TAILORED_CV,
    mutationFn: ({ offerId, note }: { offerId: string; note: string }) =>
      unwrap(api.POST("/offers/{offer_id}/cv", { params: { path: { offer_id: offerId } }, body: { note } })),
    onSuccess: (saved, { offerId }) => showCv(queryClient, offerId, saved.cv),
  });
}

/** Whether a CV is being written for this offer, asked for here or before the user left it. */
export function useTailoredCvWriting(offerId: string): boolean {
  const offers = useMutationState({
    filters: { mutationKey: WRITE_TAILORED_CV, status: "pending" },
    select: (mutation) => (mutation.state.variables as { offerId: string } | undefined)?.offerId,
  });
  return offers.includes(offerId);
}

/** Keep the CV as the user changed it, on one page; null forgets it. */
export function useSaveTailoredCv() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({ offerId, content }: { offerId: string; content: Schemas["CvContent"] | null }) =>
      unwrap(api.PUT("/offers/{offer_id}/cv", { params: { path: { offer_id: offerId } }, body: { content } })),
    onSuccess: (saved, { offerId }) => showCv(queryClient, offerId, saved?.cv ?? null),
  });
}

/** Archive an offer the user applied to, or put it back with the applications; its status stays. */
export function useSaveArchived() {
  const queryClient = useQueryClient();
  return useMutation({
    scope: { id: "tracking" },
    mutationFn: ({ offerId, archived }: { offerId: string; archived: boolean }) =>
      unwrap(
        api.PUT("/offers/{offer_id}/archived", {
          params: { path: { offer_id: offerId } },
          body: { archived },
        }),
      ),
    onSuccess: (tracking, { offerId }) => {
      queryClient.setQueryData<Schemas["OfferDetail"]>(keys.offer(offerId), (detail) =>
        detail ? { ...detail, tracking, summary: { ...detail.summary, archived: tracking.archived_at != null } } : detail,
      );
      void queryClient.invalidateQueries({ queryKey: keys.inbox });
    },
  });
}

/** The banner's run: polled while it runs, so its end refreshes the offers. */
export function useLastRun() {
  return useQuery({
    queryKey: keys.lastRun,
    queryFn: () => unwrap(api.GET("/last-run")),
    // Polled every two seconds while the run goes (its current step); the API allows an address
    // 120 requests a minute.
    refetchInterval: (query) => (query.state.data?.state === "running" ? 2000 : false),
  });
}

/** Start a run, the last day read back unless `start` asks for more (the onboarding's first run).
 * Refused too, the banner's run is asked again: a run already going (the daily one, or one started
 * from another tab) shows with its progress and its actions. */
export function useStartRun() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (start?: Schemas["RunStart"]) => unwrap(api.POST("/runs", { body: start })),
    onSettled: () => queryClient.invalidateQueries({ queryKey: keys.lastRun }),
  });
}

/** Stop the run going; the banner then shows it stopping, then stopped. Refused too, the banner's
 * run is asked again: a run that ended just before shows as it ended. */
export function useStopRun() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (runId: string) => unwrap(api.POST("/runs/{run_id}/stop", { params: { path: { run_id: runId } } })),
    onSettled: () => queryClient.invalidateQueries({ queryKey: keys.lastRun }),
  });
}

/** Run again the failed sources of the latest run that ran, while no run goes: its status is that
 * run's, going while they are read, then completed with what they found. Refused too, the banner's
 * run and the history are asked again. */
export function useRerunFailedSources() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (runId: string) => unwrap(api.POST("/runs/{run_id}/rerun", { params: { path: { run_id: runId } } })),
    onSettled: () => Promise.all([keys.lastRun, keys.runHistory].map((queryKey) => queryClient.invalidateQueries({ queryKey }))),
  });
}

/** Called when a run qualifies an offer, and when it ends: its offers appear, and the sites it read
 * end a fresh start (the banner follows the last run on its own). */
export function useRefreshAfterRun() {
  const queryClient = useQueryClient();
  return useCallback(
    () => Promise.all([keys.inbox, keys.storedOffers].map((queryKey) => queryClient.invalidateQueries({ queryKey }))),
    [queryClient],
  );
}

/** The settings that apply: the defaults of the code with what the user changed. */
export function useSettings() {
  return useQuery({
    queryKey: keys.settings,
    queryFn: () => unwrap(api.GET("/settings")),
  });
}

/** Change the settings: the API takes only the fields that change, laid over those in force (a
 * default no field changed keeps following the code), and answers the settings as they now apply.
 * The inbox is read again, as some of them shape it (the lowest score shown, the archive's delay). */
export function useSaveSettings() {
  const queryClient = useQueryClient();
  return useMutation({
    // One save after the other: a slider moved with the keyboard saves at each step, in that order.
    scope: { id: "settings" },
    mutationFn: (changes: Record<string, unknown>) => unwrap(api.PATCH("/settings", { body: changes })),
    onSuccess: (saved) => {
      queryClient.setQueryData(keys.settings, saved);
      void queryClient.invalidateQueries({ queryKey: keys.inbox });
    },
  });
}

/** The one profile; null before the onboarding saved it. */
export function useProfile() {
  return useQuery({
    queryKey: keys.profile,
    queryFn: async () => {
      try {
        return await unwrap(api.GET("/profile"));
      } catch (error) {
        if (error instanceof ApiError && error.status === 404) return null;
        throw error;
      }
    },
  });
}

/** Replace the profile: the API validates it whole and saves nothing when a field is invalid. */
export function useSaveProfile() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (body: Schemas["Profile"]) => unwrap(api.PUT("/profile", { body })),
    onSuccess: (saved) => queryClient.setQueryData(keys.profile, saved),
  });
}

/** The search keywords, in the order the sources run them; none saved yet is an empty list. */
export function useSearchKeywords() {
  return useQuery({
    queryKey: keys.keywords,
    queryFn: async () => {
      try {
        const saved = await unwrap(api.GET("/profile/keywords"));
        return saved.keywords;
      } catch (error) {
        if (error instanceof ApiError && error.status === 404) return [];
        throw error;
      }
    },
  });
}

export function useSaveSearchKeywords() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (keywords: string[]) => unwrap(api.PUT("/profile/keywords", { body: { keywords } })),
    onSuccess: (saved) => queryClient.setQueryData(keys.keywords, saved.keywords),
  });
}

const PROPOSE_KEYWORDS = ["propose-keywords"] as const;
// How many times the onboarding ended in this tab. A proposal keeps the count it was asked under:
// one asked before the end lands too late to be shown.
let onboardingsEnded = 0;

/** One LLM call that proposes keywords from the profile; neither the keywords nor the title words
 * are saved. During the onboarding, the API keeps the proposal with the profile until it ends
 * (`useKeywordsProposal` reads it), so a reload or another step finds the same suggestions; outside
 * it, they stay in this tab's cache. The page that
 * asked may be gone when they arrive: they reach the cache all the same. */
export function useProposeSearchKeywords() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationKey: PROPOSE_KEYWORDS,
    // One after the other: an earlier proposal never lands over a later one.
    scope: { id: "propose-keywords" },
    mutationFn: () => unwrap(api.POST("/profile/keywords/generate")),
    onMutate: () => onboardingsEnded,
    onSuccess: (proposal, _variables, askedUnder) => {
      if (askedUnder !== onboardingsEnded) return; // the onboarding ended meanwhile
      queryClient.setQueryData(keys.keywordsProposal, proposal);
    },
  });
}

/** The last keyword proposal, whichever page asked for it: still going, or failed (its error). */
export function useLastKeywordsProposal(): { pending: boolean; error: Error | null } {
  const states = useMutationState({ filters: { mutationKey: PROPOSE_KEYWORDS }, select: (mutation) => mutation.state });
  // A proposal asked before the onboarding ended is not this page's (its count is set once it starts).
  const last = states.filter((state) => state.context === undefined || state.context === onboardingsEnded).at(-1);
  return { pending: last?.status === "pending", error: last?.status === "error" ? last.error : null };
}

type ProposalReads = { looking_for: string; avoid: string };

const sameReads = (one: ProposalReads, other: ProposalReads) =>
  one.looking_for.trim() === other.looking_for.trim() && one.avoid.trim() === other.avoid.trim();

const keywordsProposalQuery = {
  queryKey: keys.keywordsProposal,
  queryFn: () => unwrap(api.GET("/profile/keywords/proposal")),
  // Only this tab changes it, and it puts each new proposal in the cache itself.
  staleTime: Infinity,
};

/** During the onboarding, asks for the keywords ahead of their step, in the background: once the
 * profile says what the user looks for, and again when what they look for or avoid changed since
 * the last proposal (the one on its way, else the one the API kept, even from before a reload),
 * so that the keywords step finds its suggestions ready. Never on a demo, which proposes none:
 * its keywords step would open on a failure the user never asked for. */
export function useProposeKeywordsAhead() {
  const queryClient = useQueryClient();
  const { mutate } = useProposeSearchKeywords();
  const { demo } = useContext(DemoUnavailableContext);
  return useCallback(
    async (reads: ProposalReads) => {
      if (demo || !reads.looking_for.trim()) return;
      const asked =
        queryClient.getQueryData<ProposalReads>(keys.keywordsProposalReads) ??
        (await queryClient.fetchQuery(keywordsProposalQuery).catch(() => null));
      if (asked && sameReads(asked, reads)) return;
      // No page observes it: without an endless time, the cache would drop it after a few minutes.
      queryClient.setQueryDefaults(keys.keywordsProposalReads, { gcTime: Infinity });
      queryClient.setQueryData(keys.keywordsProposalReads, reads);
      mutate();
    },
    [queryClient, mutate, demo],
  );
}

/** The last keywords the AI proposed: kept by the API during the onboarding, else those this tab
 * asked for; null when none. */
export function useKeywordsProposal() {
  return useQuery(keywordsProposalQuery);
}

/**
 * Where the onboarding stands: the step the user is on (`profile` until the profile exists), null
 * once it ended. Read once, then kept up to date by the steps themselves (`useKeepOnboardingStep`),
 * so the pages follow the step at once.
 */
export function useOnboarding() {
  return useQuery({ queryKey: keys.onboarding, queryFn: () => unwrap(api.GET("/onboarding")), staleTime: Infinity });
}

export type OnboardingStep = NonNullable<Schemas["Onboarding"]["step"]>;

/** The step the cache holds now, read without waiting for a screen to be told (`OnboardingGate`):
 * a step changed just before a navigation is already there for the page it leads to. */
export function onboardingStepNow(queryClient: QueryClient): OnboardingStep | null | undefined {
  return queryClient.getQueryData<Schemas["Onboarding"]>(keys.onboarding)?.step;
}

/** Keeps the step the user is on, in the cache at once and in the API behind: a reload or another
 * page brings the user back to it. A failure only means a reload lands on the step kept before. */
export function useKeepOnboardingStep() {
  const queryClient = useQueryClient();
  const { mutate } = useMutation({
    // One after the other, so the last step the user reached is the one the API keeps.
    scope: { id: "onboarding-step" },
    mutationFn: (step: OnboardingStep) => unwrap(api.PUT("/onboarding", { body: { step } })),
  });
  return useCallback(
    (step: OnboardingStep) => {
      queryClient.setQueryData<Schemas["Onboarding"]>(keys.onboarding, { step });
      mutate(step);
    },
    [queryClient, mutate],
  );
}

/** Ends the onboarding (its first run started, or left for later): no page leads back to it, and
 * the API forgets the keywords the AI proposed for it, as this tab does at once. */
export function useEndOnboarding() {
  const queryClient = useQueryClient();
  const { mutate } = useMutation({
    scope: { id: "onboarding-step" },
    mutationFn: () => unwrap(api.PUT("/onboarding", { body: { step: null } })),
  });
  return useCallback(() => {
    onboardingsEnded += 1;
    queryClient.setQueryData<Schemas["Onboarding"]>(keys.onboarding, { step: null });
    queryClient.setQueryData(keys.keywordsProposal, null);
    queryClient.removeQueries({ queryKey: keys.keywordsProposalReads });
    mutate();
  }, [queryClient, mutate]);
}

/** The runs, newest first, with their totals. */
export function useRunHistory() {
  return useQuery({
    queryKey: keys.runHistory,
    queryFn: () => unwrap(api.GET("/run-history", { params: { query: { limit: 30 } } })),
  });
}

/** Read the history again: once a run ends, a rerun having changed the row of the run it completed. */
export function useRefreshRunHistory() {
  const queryClient = useQueryClient();
  return useCallback(() => queryClient.invalidateQueries({ queryKey: keys.runHistory }), [queryClient]);
}

/** The sources of the deployment with their name and logo: the interface knows none itself. */
export function useSources() {
  return useQuery({
    queryKey: keys.sources,
    queryFn: () => unwrap(api.GET("/sources")),
    staleTime: Infinity,
  });
}

/** OpenRouter's models a step can use, and each step's default: the API reads the list once a day. */
export function useModelChoices() {
  return useQuery({
    queryKey: keys.modelChoices,
    queryFn: () => unwrap(api.GET("/models")),
    staleTime: 60 * 60 * 1000,
  });
}

/** The cities whose name starts with what the user typed, for the home area; none asked for an
 * empty text. The previous choices stay while the next ones load. */
function citiesNamed(typed: string) {
  return unwrap(api.GET("/cities", { params: { query: { query: typed } } }));
}

export function useCitySearch(query: string) {
  const typed = query.trim();
  return useQuery({
    queryKey: keys.cities(typed),
    queryFn: typed ? () => citiesNamed(typed) : skipToken,
    placeholderData: keepPreviousData,
    staleTime: Infinity,
  });
}

/** The cities a text names, once its answer lands: the one `useCitySearch` asked for, if on its
 * way, or a new one. */
export function useFindCities(): (query: string) => Promise<Schemas["CityInfo"][]> {
  const queryClient = useQueryClient();
  return useCallback(
    (query: string) => {
      const typed = query.trim();
      return queryClient.fetchQuery({ queryKey: keys.cities(typed), queryFn: () => citiesNamed(typed), staleTime: Infinity });
    },
    [queryClient],
  );
}

/** The city of the home area, by its id, to show its name; none asked for no id. */
export function useCity(cityId: number | null | undefined) {
  return useQuery({
    queryKey: keys.city(cityId ?? 0),
    queryFn: cityId ? () => unwrap(api.GET("/cities/{city_id}", { params: { path: { city_id: cityId } } })) : skipToken,
    staleTime: Infinity,
  });
}

/** A source's name as its module writes it ("Free-Work"), its id until the sources are loaded. */
export function useSourceName(): (source: string) => string {
  const { data } = useSources();
  return useCallback((source: string) => data?.find((info) => info.name === source)?.display_name ?? source, [data]);
}

/** The first profile: the user's own identity and what they look for, on the defaults. */
export function useStartOwnProfile() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (start: Schemas["OwnProfileStart"]) => expectNoContent(api.POST("/onboarding/own-profile", { body: start })),
    onSuccess: () => {
      // The API kept the next step with the profile: the page it leads to finds it at once.
      queryClient.setQueryData<Schemas["Onboarding"]>(keys.onboarding, { step: "criteria" });
      return queryClient.invalidateQueries();
    },
  });
}

/**
 * The identity a LinkedIn PDF tells, read by the API for what the user looks for (one LLM call,
 * nothing saved).
 */
export function useImportLinkedinPdf() {
  return useMutation({
    mutationFn: async ({ pdf, lookingFor }: { pdf: Blob; lookingFor: string }) =>
      unwrap(api.POST("/identity/from-linkedin-pdf", { body: { pdf_base64: await fileAsBase64(pdf), looking_for: lookingFor } })),
  });
}

/** Every offer stored by the inbox's tab it is listed in (the lowest score shown hides none), and
 * whether the next run is a first run, no site read yet. */
export function useStoredOffers({ enabled = true }: { enabled?: boolean } = {}) {
  return useQuery({
    queryKey: keys.storedOffers,
    queryFn: () => unwrap(api.GET("/stored-offers")),
    enabled,
  });
}

/** Delete the offers of these tabs with what the runs remembered of them: the inbox, its counts and
 * the offers open are read again. Refused, the banner's run is asked again: a run that started
 * meanwhile shows. */
export function useDeleteOffers() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (tabs: InboxTab[]) => unwrap(api.DELETE("/stored-offers", { params: { query: { tab: tabs } } })),
    onSuccess: (stored) => {
      queryClient.setQueryData(keys.storedOffers, stored);
      void queryClient.invalidateQueries({ queryKey: keys.inbox });
      queryClient.removeQueries({ queryKey: ["offer"] });
    },
    onError: () => queryClient.invalidateQueries({ queryKey: keys.lastRun }),
  });
}

/** Start again from zero: the API deletes everything of the user's, and every answer kept here goes
 * with it, so each page asks the API again (the onboarding first, with no profile). Refused, the
 * banner's run is asked again: a run that started meanwhile shows. */
export function useStartAgain() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: () => expectNoContent(api.DELETE("/data")),
    // `clear` notifies no screen: the navigation to the onboarding that follows (StartAgainButton)
    // remounts every page, so each asks the API again. Never call it without that navigation.
    onSuccess: () => queryClient.clear(),
    onError: () => queryClient.invalidateQueries({ queryKey: keys.lastRun }),
  });
}

/** Sign in with the app's password: the API sets the session's cookie, and the pages come back. */
export function useSignIn() {
  return useMutation({
    mutationFn: (password: string) => expectNoContent(api.POST("/session", { body: { password } })),
    onSuccess: reportSignedIn,
  });
}

/** Sign this browser out: the API removes its cookie, and the sign-in page replaces the pages. */
export function useSignOut() {
  return useMutation({
    mutationFn: () => expectNoContent(api.DELETE("/session")),
    onSuccess: reportSignedOut,
  });
}

/** The signed-in user: their time zone, the app's version, and whether the instance is a demo. */
export function useUser() {
  return useQuery({
    queryKey: keys.user,
    queryFn: () => unwrap(api.GET("/me")),
    staleTime: Infinity,
  });
}

/** Save the user's time zone with the settings (`lib/time-zone.ts`). */
export function useSaveTimeZone() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (timeZone: string) => unwrap(api.PATCH("/settings", { body: { time_zone: timeZone } })),
    onSuccess: (saved) => {
      queryClient.setQueryData(keys.settings, saved);
      queryClient.setQueryData<Schemas["User"]>(keys.user, (user) => (user ? { ...user, time_zone: saved.time_zone } : user));
    },
  });
}


