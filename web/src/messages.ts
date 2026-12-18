/**
 * The texts of the interface, in English, its one language (docs/decisions.md, "English only"):
 * every visible string comes from here, read as `messages`; a text that changes with a number is a
 * function of it.
 */

/** The ids of the criteria every offer is scored on (analysis/criteria.py). */
export type CriterionId = "work_fit" | "skills_fit" | "role_fit" | "clarity";

// The locale of dates and numbers: a European English (day before month, 24-hour clock).
export const LOCALE = "en-GB";

export const messages = {
  appName: "IndiJobHunter",
  appVersion: (version: string) => `Version ${version}`,
  nav: {
    label: "Main navigation",
    offers: "Offers",
    history: "History",
    profile: "Profile",
    keywords: "Keywords",
    criteria: "Search criteria",
    sources: "Sources",
    settings: "Settings",
    faq: "FAQ",
    signOut: "Sign out",
    openMenu: "Open the menu",
  },
  // A demo instance, open to anyone (docs/deployment.md, "A demo instance").
  demo: {
    label: "Demo",
    text: "Everyone shares this demo: the profile and the offers are invented, and changes are visible to all and reset every hour. Runs, keyword generation, the LinkedIn import and application drafts are off.",
    install: "Install it to run your own search",
    // The window a control the demo does not offer opens instead of acting (demo-unavailable.tsx).
    unavailable: {
      title: "Not in the demo",
      run: "A run searches the job sites for new offers and scores them against your profile. Instead, the demo shows runs that already happened: install the app to search for your own missions.",
      profileImport: "The import has the AI read the PDF LinkedIn exports from your profile. The demo's profile is invented: install the app to import yours.",
      keywordGeneration: "The AI proposes keywords from your profile. In the demo, change the keywords by hand, or install the app to get keywords suggested for you.",
      deleteOffers: "Everyone shares the demo's offers, so deleting them is off here. Any change to them is reset every hour.",
      startAgain: "Everyone shares the demo, so starting again from zero is off here. Any change is reset every hour.",
      dailyRun: "The daily run searches for new offers every day at the time you choose. The demo does not run one: install the app to have your search run every day.",
      offerLink: "The demo's offers are invented, so their links lead nowhere. In your own install, this opens the offer on the site that lists it.",
      applicationDraft: "The AI drafts your application to an offer from your profile and the offer's text. The demo shows a draft on the offer under Applied: install the app to have yours written.",
    },
  },
  theme: {
    label: "Theme",
    hint: "By default the interface follows your system's theme. Kept in this browser.",
    system: "System",
    light: "Light",
    dark: "Dark",
  },
  // The texts of the shadcn/ui components, read by screen readers.
  ui: {
    close: "Close",
    sidebar: "Menu",
    sidebarDescription: "The pages of the app.",
    toggleSidebar: "Show or hide the menu",
  },
  signIn: {
    title: "Sign in",
    intro: "Enter the app's password: INDIJOBHUNTER_APP_PASSWORD, in the app's .env file or its host's variables.",
    password: "Password",
    signIn: "Sign in",
    signingIn: "Signing in…",
    wrongPassword: "This is not the app's password.",
    tooManyAttempts: "Too many attempts: try again in a minute.",
    failed: "Signing in failed. Try again in a moment.",
  },
  trackingStatus: {
    label: "Tracking status",
    to_review: "To review",
    interested: "Interested",
    applied: "Applied",
    dismissed: "Dismissed",
  },
  // Why an offer is dismissed, in one click.
  dismissalReason: {
    rate: "Rate",
    work_mode: "Place or work mode",
    contract: "Not freelance",
    stack: "Stack",
    seniority: "Seniority",
    trade: "Not my trade",
    client: "Client or sector",
    unavailable: "No longer available",
    unclear: "Unclear offer",
    other: "Other",
  },
  trackingStatusCount: (status: string, count: number) => `${status} (${count})`,
  score: {
    label: (score: number) => `Score ${score} out of 100`,
  },
  // The criteria every offer is scored on (analysis/criteria.py).
  criteria: {
    work_fit: "What you look for",
    skills_fit: "Skills",
    role_fit: "Role and level",
    clarity: "Clarity of the offer",
  } satisfies Record<CriterionId, string>,
  facts: {
    dailyRate: (rate: string, currency: string) => `${rate} ${currency}/day`,
    atLeast: (amount: string) => `≥ ${amount}`,
    atMost: (amount: string) => `≤ ${amount}`,
    hourlyRate: (rate: string, currency: string) => `${rate} ${currency}/h`,
    // A pay per month, and what it pays a day over the working days of a month.
    monthlyPay: (pay: string, currency: string) => `${pay} ${currency}/month`,
    monthlyPayAndRate: (pay: string, rate: string, currency: string) => `${pay} ${currency}/month, ≈ ${rate} ${currency}/day`,
    fixedPrice: (budget: string, currency: string) => `Fixed price ${budget} ${currency}`,
    // A fixed price's estimated work, and what it pays a day over the fewest days.
    effortDays: (days: string) => `${days} days of work`,
    effortDaysAndRate: (days: string, rate: string, currency: string) => `${days} days of work, ≈ ${rate} ${currency}/day`,
    effortNotCounted: "Work not counted",
    fullRemote: "Full remote",
    fullRemoteFrom: (regions: string) => `Full remote from: ${regions}`,
    hybrid: "Hybrid",
    onsite: "On site",
    zoneRange: (from: string, to: string) => `${from} to ${to}`,
    timeZone: (zones: string) => `${zones} hours`,
    timeZoneOverlap: (zones: string, hours: string) => `${hours} h overlap with ${zones}`,
    // The name of each fact, shown on hover and read by screen readers.
    labels: {
      dailyRate: "Daily rate",
      hourlyRate: "Hourly rate",
      monthlyPay: "Monthly pay",
      fixedPrice: "Fixed price",
      effort: "Estimated work",
      workMode: "Work mode",
      location: "Location",
      timeZone: "Working hours",
      duration: "Duration",
      client: "Company",
      language: "Language of the offer",
      unconfirmed: "To check before applying",
      dismissalReason: "Dismissed for",
    },
    // What the profile requires and the offer does not state, to check before applying.
    unconfirmed: {
      notStated: (names: string) => `Not stated: ${names}`,
      names: { work_mode: "work mode", contract: "contract", duration: "duration" },
    },
    today: "today",
    yesterday: "yesterday",
  },
  offers: {
    filters: "Filter by status",
    // The Filters button, its window and its seven filters, each choice with how many offers it shows.
    filterButton: "Filters",
    filterGroups: {
      workMode: "Work mode",
      country: "Location",
      period: "Publication date",
      contract: "Contract type",
      pay: "Pay",
      duration: "Duration",
      source: "Source",
    },
    periods: {
      "24h": "24 hours",
      "7d": "7 days",
      "30d": "30 days",
    },
    contracts: {
      freelance: "Freelance",
      permanent: "Permanent",
      unknown: "Not stated",
    },
    pays: {
      rate: "Daily, hourly or monthly rate",
      fixed_price: "Fixed price",
      unknown: "Not stated",
    },
    durations: {
      short: "Under 2 months",
      intermediate: "2 to 6 months",
      long: "6 months or more",
      unknown: "Not stated",
    },
    // The lowest score shown, set from the "To review" tab: the setting `min_score_shown`.
    minScore: {
      // The button beside the filters, its value after a colon.
      short: "Lowest score",
      label: "Lowest score shown",
      hint: "An offer to review scored below it is hidden, but kept: lower the score to see it again. An offer scored under 50 is never kept; an offer you already sorted always shows.",
      saveFailed: "The lowest score shown could not be saved.",
      // Under an empty "To review" list, while the score is above 50: the setting stays from one day to the next.
      mayHide: (score: number) => `The lowest score shown, ${score}, may be hiding offers to review.`,
      lower: "Lower it to 50",
    },
    // The search of the list, from the toolbar: a button that opens a field under it.
    search: {
      button: "Search",
      label: "Search the offers",
      placeholder: (tab: string) => `Search in ${tab}`,
      clear: "Clear the search",
      empty: (words: string) => `No offer here matches “${words}”.`,
    },
    choiceCount: (n: number) => `(${n})`,
    clearFilters: "Clear all",
    showOffers: (n: number) => (n === 0 ? "No offer" : n === 1 ? "Show 1 offer" : `Show ${n} offers`),
    // An offer a run found today that the user has not opened yet.
    newOffer: "New",
    newOfferHint: "Found today, not opened yet",
    emptyFiltered: "No offer matches these filters.",
    headline: {
      to_review: (n: number) => (n === 0 ? "All reviewed" : n === 1 ? "1 offer to review" : `${n} offers to review`),
      interested: (n: number) => (n === 1 ? "1 interesting offer" : `${n} interesting offers`),
      applied: (n: number) => (n === 1 ? "1 application" : `${n} applications`),
      dismissed: (n: number) => (n === 1 ? "1 dismissed offer" : `${n} dismissed offers`),
      archived: (n: number) => (n === 1 ? "1 archived offer" : `${n} archived offers`),
    },
    // The inbox's tab of the offers archived, whatever their status.
    archivedTab: "Archived",
    // Under a list, which shows 50 offers at a time.
    showMore: (left: number) => (left === 1 ? "Show 1 more offer" : `Show more (${left} left)`),
    // Shown on an archived offer, under its status.
    archived: "Archived",
    archive: "Archive",
    unarchive: "Back to Applied",
    empty: "Nothing here yet.",
    loadFailed: "The offers could not be loaded.",
    retry: "Try again",
    back: "Back to the offers",
    published: (when: string) => `published ${when}`,
    openOn: (host: string) => `View on ${host}`,
    openTrace: "View the AI calls in LangSmith",
    openTraceHint: "What the AI received and answered for this offer, kept 14 days.",
    scoreDetail: "Score detail",
    relevance: "Relevance",
    note: "Note",
    notePlaceholder: "Why you keep or dismiss it",
    dismissNotePlaceholder: "A detail, if you like, then a reason",
    dismissWhy: "Why dismiss it?",
    // A dismissed offer's reason, changed from its detail on a phone.
    dismissedWhy: "Why was it dismissed?",
    addReason: "Add a reason",
    changeReason: ", change the reason",
    dismissWithoutReason: "No reason",
    saveFailed: "The change could not be saved.",
    unknown: "Not stated",
    // The draft of an application to the offer, written by the AI on request (application-draft.tsx).
    draft: {
      title: "Application draft",
      entry: "Applying? The AI drafts your message to the client from your profile and this offer.",
      entryKept: "Your draft is kept with this offer.",
      start: "Draft",
      open: "Open the draft",
      readsTitle: "What the AI reads",
      readsHint: "Who you are and what you look for, the offer and why it scored. It never invents an experience nor states a rate.",
      readsProfile: "Your profile",
      readsOffer: "This offer",
      readsScore: "Its score's reasons",
      note: "Your note, if you like",
      noteHint: "An experience to put forward, a tone, a detail to add.",
      notePlaceholder: "Put forward my last mission, keep it short",
      writeTitle: "Write it",
      write: "Write the draft",
      writeAgain: "Write a new draft",
      writeAgainHint: "A new draft replaces this one: you are asked first.",
      writing: "Writing the draft…",
      writingHint: "Writing your draft from your profile and this offer…",
      writeFailed: "The draft could not be written. Try again.",
      empty: "Your draft shows here, ready to change.",
      replace: "A new draft replaces this one, with your changes.",
      replaceConfirm: "Replace it",
      replaceCancel: "Keep this one",
      text: "Your draft",
      toolbar: {
        label: "Formatting",
        bold: "Bold",
        italic: "Italic",
        bulletList: "Bulleted list",
        orderedList: "Numbered list",
        undo: "Undo",
        redo: "Redo",
      },
      gaps: "Not in your profile: add these yourself if they are true.",
      keptHint: "Kept with the offer. Clear it and save to remove it.",
      unsaved: "Unsaved changes",
      tooLong: (over: number) => `Too long to save: shorten it by ${over.toLocaleString("en")} characters, formatting included.`,
      saving: "Saving…",
      saved: "Saved",
      save: "Save",
      copy: "Copy",
      copied: "Copied",
    },
  },
  run: {
    // The banner's name for screen readers.
    banner: "The latest run",
    start: "Start a run",
    running: "Run in progress",
    never: "No run yet",
    lastAt: (day: string, time: string) => `Run ${day} at ${time}`,
    failed: "Last run failed",
    skipped: "Last run skipped",
    stopped: "Last run stopped",
    // A restart of the API cut it short and it could not be picked up again.
    interrupted: "Last run interrupted",
    interruptedNote: "A restart cut it short. Start it again.",
    // Picked up where it was after a restart of the API: its earlier steps are not shown again.
    resumed: "Picked up after a restart",
    // Its user asked to stop it: it ends at its next step.
    stopping: "Stopping the run…",
    failedSources: (names: string) => `Failed sources: ${names}`,
    // Reading again the failed sources of the latest run, whose figures it then completes.
    rerun: (names: string) => `Run ${names} again`,
    rerunning: (names: string) => `Running ${names} again…`,
    // How the latest run of the failed sources again ended, after when it ended ("today at 10:12").
    rerunEnded: {
      when: (day: string, time: string) => `${day} at ${time}`,
      completed: (names: string, when: string, found: number, qualified: number) =>
        found === 0
          ? `${names} run again ${when}: no new offer`
          : `${names} run again ${when}: ${found} new ${found === 1 ? "offer" : "offers"}, ${qualified} qualified`,
      failedAgain: (names: string, when: string) => `${names} failed again ${when}`,
      stopped: (names: string, when: string) => `You stopped running ${names} again ${when}`,
      interrupted: (names: string, when: string) => `A restart cut running ${names} again short ${when}`,
      failed: (names: string, when: string) => `Running ${names} again stopped on an error ${when}`,
    },
    // The step running now, by the name of its graph node (docs/run-graph.md).
    stages: {
      summarize_triage: "learning from your triaged offers",
      plan_collection: "getting ready",
      collect_offers: "collecting offers",
      pre_filter_offers: "duplicates and exclusions",
      // Each offer's way, from relevance to score: the banner's step while the offers go.
      analyse_offer: "analysing the offers",
      rate_relevance: "relevance sorting",
      fetch_offer_details: "reading the listings",
      qualify_offer: "analysing and scoring",
      emit_and_commit: "saving",
    } as Record<string, string>,
    // Branches of the step finished out of those it runs (sources or offers).
    stageProgress: (finished: number, total: number) => `${finished} / ${total}`,
    startFailed: "The run could not start.",
    // A link under that text, to the page of what the run needs and the profile lacks.
    completeOn: (page: string) => `Complete it on the ${page} page`,
  },
  funnel: {
    liveDetails: "See live details",
    title: {
      running: "Run in progress",
      completed: "Run completed",
      failed: "Run failed",
      stopped: "Run stopped",
      interrupted: "Run interrupted",
    } as Record<string, string>,
    started: (time: string, elapsed: string) => `Started at ${time} · ${elapsed}`,
    // What the run is doing between the steps the funnel shows.
    now: (step: string) => `Now: ${step}`,
    stepByStep: "Step by step",
    // The "i" after a step's name, and what the step does for the user.
    about: (step: string) => `What “${step}” does`,
    explain: {
      summarize_triage:
        "Reads again the offers you kept or dismissed in the last two weeks to learn what you like and what you avoid, which the scoring takes into account on top of your criteria.",
      collect_offers: "Reads the new offers published on each site you search, with your keywords where the site has a search.",
      pre_filter_offers:
        "Sets aside the offers already seen in earlier runs and the duplicates (the same offer on several sites, or found by several keywords), then the offers your profile excludes: words in their title, language, work mode, contract, mission duration, daily rate.",
      rate_relevance: "Keeps the offers that match what you look for, from their listing, and sets the others aside.",
      fetch_offer_details: "Opens the full listing of the offers kept, when the site only showed a summary.",
      qualify_offer:
        "Reads each offer in full: sets aside those that miss your criteria (language, budget, work mode, contract, duration, rate, time zone, a fixed price too low for its work), then scores the others against your profile.",
    } as Record<string, string>,
    // What learning from the triage gave: offers read again, preferences learned.
    learning: {
      decisions: (n: number): string => (n === 1 ? "triaged offer read again" : "triaged offers read again"),
      patterns: (n: number): string => (n === 1 ? "preference learned" : "preferences learned"),
      reused: (n: number): string =>
        n === 0
          ? "Your triage did not change since the last learning, which found no clear preference."
          : `Your triage did not change: ${n === 1 ? "the preference already learned is used again" : `the ${n} preferences already learned are used again`}.`,
      tooFew: "Not enough offers triaged in the last two weeks to learn from yet.",
      failed: "Learning could not be done for this run; the scoring followed your criteria alone.",
    },
    // After a step's figure: what it passed on to the next one.
    kept: (step: string, n: number): string => {
      const labels: Record<string, string> = {
        collect_offers: n === 1 ? "offer collected" : "offers collected",
        // Not "new offers": History's row counts every new offer, these are those left once the
        // profile's exclusions set some aside.
        pre_filter_offers: "within your criteria",
        rate_relevance: "relevant",
        fetch_offer_details: "read in full",
        qualify_offer: "kept for you",
      };
      return labels[step] ?? step;
    },
    // After a figure: why those offers went no further. `excluded` while the step goes.
    setAside: (reason: string, n: number): string => {
      const one = n === 1;
      const reasons: Record<string, string> = {
        already_seen: "already seen",
        merged: one ? "duplicate" : "duplicates",
        excluded: "set aside",
        title: "set aside by their title",
        language: "in another language",
        work_mode: "place or work mode not accepted",
        contract: "contract not accepted",
        duration: "duration not accepted",
        daily_rate: "rate too low",
        time_zone: "time zone out of reach",
        budget: "budget too small",
        fixed_price_rate: "fixed price too low for the work",
        relevance: "not relevant enough",
        score: "scored under 50",
      };
      return reasons[reason] ?? reason;
    },
    errors: "in error, retried at the next run",
    // A source under the collection or the reading of the listings: its state, and for screen
    // readers what its figure counts.
    source: {
      reading: "reading for",
      failed: "failed",
      stopped: "interrupted",
      offers: (n: number): string => (n === 1 ? "offer collected" : "offers collected"),
      pages: "listings gone through",
    },
  },
  stopRun: {
    stop: "Stop the run",
    stopping: "Stopping…",
    confirmTitle: "Stop this run?",
    confirmExplain: "The offers it has already shown you stay. The rest of its work is not kept: the next run will look at these offers again.",
    keepGoing: "Keep it going",
    failed: "The run could not be stopped.",
  },
  errors: {
    limitReached: "Too many requests at once. Try again in a minute.",
    runInProgress: "A run of this profile is already in progress.",
    unavailable: "The service is unavailable for a moment. Try again shortly.",
    modelKeyRefused: "OpenRouter refuses the app's key. Put a valid key in OPENROUTER_API_KEY, in the app's .env file or its host's variables, then start the app again.",
    modelCreditsExhausted: "The app's OpenRouter account lacks credit. Top it up on openrouter.ai, then try again.",
  },
  form: {
    // A number of days, as a slider shows it: the archive's delay, the first run's days.
    days: (n: number) => (n === 1 ? "1 day" : `${n} days`),
    save: "Save",
    saving: "Saving…",
    reset: "Cancel",
    saveField: (field: string) => `Save “${field}”`,
    cancelField: (field: string) => `Cancel the changes to “${field}”`,
    saveFailed: "Not saved: saving failed. Try again.",
    saved: "Saved",
    remove: (what: string) => `Remove “${what}”`,
    seeMore: "See more",
    seeLess: "See less",
    emptyLine: "empty line",
    addTerm: "Add, then Enter",
    addCountry: "Add a country",
    notANumber: "A number is expected, for example 2 or 1.5.",
    /** The API's validation messages, said in plain words; any other one is shown as it is. */
    issue: (message: string) => {
      const rules: [RegExp, (...groups: string[]) => string][] = [
        [/^Field required$/, () => "Required."],
        [/^List should have at least (\d+) items?/, (n) => (n === "1" ? "At least one item." : `At least ${n} items.`)],
        [/^Input should be greater than or equal to (\S+)$/, (n) => `At least ${n}.`],
        [/^Input should be greater than (\S+)$/, (n) => `More than ${n}.`],
        [/^Input should be less than or equal to (\S+)$/, (n) => `At most ${n}.`],
        [/^Input should be a valid (number|integer)/, () => "A whole or decimal number is expected."],
        [/^String should have at least 1 character/, () => "Required."],
        [/^String should have at most (\d+) characters?/, (n) => `At most ${n} characters.`],
        [/^List should have at most (\d+) items?/, (n) => `At most ${n} items.`],
        [/is not a two-letter language code$/, () => "Two-letter codes only: en, fr…"],
        [/^(\d+) keywords? at most$/, (n) => (n === "1" ? "1 keyword at most." : `${n} keywords at most.`)],
        [/^(\d+) countr(?:y|ies) at most$/, (n) => (n === "1" ? "1 country at most." : `${n} countries at most.`)],
        [/^(\d+) sources? at most$/, (n) => (n === "1" ? "1 source at most." : `${n} sources at most.`)],
        [/^unknown country or region/, () => "Unknown country or region."],
        [/^say in a few words what you look for$/, () => "Say in a few words the missions you want."],
      ];
      for (const [pattern, say] of rules) {
        const match = pattern.exec(message);
        if (match) return say(...match.slice(1));
      }
      return message;
    },
  },
  lookingFor: {
    label: "The missions you want",
    hint: "In a few sentences, your own way: it is what judges how relevant offers are, scores them and proposes your keywords.",
    placeholder:
      "E.g.: data engineering and AI missions: data pipelines, analytics engineering and LLM features such as retrieval-augmented generation, remote or a few days a week on site.",
    required: "Say in a few words the missions you want.",
    avoidLabel: "What you want to avoid",
    avoidHint: "Optional. An offer that is clearly one of these is set aside before it is scored.",
    avoidPlaceholder: "E.g.: pure BI dashboard building, IT support, sales or pre-sales roles.",
    guessed:
      "The AI guessed these two lists from your LinkedIn profile: a first draft. Rewrite them so they say what you really want, one point per line.",
  },
  linkedinImport: {
    title: "Import your LinkedIn profile",
    steps: [
      "On LinkedIn, open your profile.",
      "Under your name, click “Resources” (or “More”), then “Save to PDF”.",
      "Drop the file here: the AI analyses it at once and fills the fields, keeping your texts' layout.",
      "Check each field.",
    ],
    privacy: "The file's text is sent to the AI model for the analysis; neither the file nor its text is kept.",
    reimport: "Re-import your profile",
    dialogTitle: "Re-import your profile from LinkedIn",
    dialogDescription: "The fields your LinkedIn profile tells are replaced; the others keep their value. Skills and languages are saved at once, each text when you save it under its field.",
    drop: "Drop your LinkedIn profile's PDF here for the AI to analyse it",
    choose: "Choose the file",
    change: "Choose another file",
    analysing: "Analysing your profile…",
    analysingNote: "The AI is reading your LinkedIn profile. It takes a few seconds.",
    analysed: "Analysis done",
    analysedNote: "Your profile is filled in: check each field.",
    done: "Profile imported: check each field before saving.",
    unreadable: "This file cannot be read: choose the PDF LinkedIn exports from your profile.",
    tooLarge: "This file is too large: a LinkedIn profile's PDF weighs less than 2 MB.",
    failed: "The import failed. Try again.",
  },
  profile: {
    loadFailed: "The profile could not be loaded.",
    identity: {
      title: "Who you are",
      description: "What judges how relevant offers are and scores them.",
      name: "Name",
      jobTitle: "Title",
      summary: "Summary",
      summaryHint: "A few sentences: what you do, and for whom.",
      skills: "Skills",
      skillsHint: "The skills missions should call for.",
      experiences: "Experiences",
      experiencesHint: "One entry per position, its lines as LinkedIn gives them.",
      addExperience: "Add an experience",
      languages: "Working languages",
      languagesHint: "An offer clearly written in another language is set aside. Add each language you work in, as a two-letter code: en, fr…",
    },
  },
  search: {
    missionsTitle: "Missions",
    missionsDescription: "What you want and what you avoid, in your own words.",
    payTitle: "Pay",
    payDescription: "An offer paid below your minimum is set aside.",
    minDailyRate: "Minimum daily rate",
    minDailyRateHint:
      "An offer whose daily rate, even at the top of its range, is lower is set aside. A rate in dollars or pounds is converted to euros, an hourly rate counted over an 8-hour day, a monthly pay over 20 working days. A fixed price is set aside too when, spread over the days its work takes, it pays less. An offer without a rate is kept. Empty: no minimum.",
    dailyRateUnit: "€/day",
    minProjectBudget: "Minimum fixed-price budget",
    minProjectBudgetHint: "A fixed-price project whose highest budget is lower or equal is set aside; a budget in dollars or pounds is converted to euros. Empty: no minimum.",
    budgetUnit: "€",
    durations: "Accepted mission durations",
    durationsHint: "An offer of another duration is set aside. An offer that states none is kept, marked to check.",
    titleExclusions: "Title words that set an offer aside",
    titleExclusionsHint:
      "Optional. Only the title is read: an offer whose title holds one of these words is set aside, while a word found only in its description sets nothing aside. Whole words, ignoring capitals and accents.",
  },
  places: {
    europe: "Europe",
    world: "World",
  },
  workMode: {
    title: "Location and work mode",
    description: "An offer in another work mode, hybrid or on site too far from you, or in a country you cannot work in is set aside. An offer that does not say is kept.",
    accepted: "Accepted work modes",
    acceptedHint: "Hybrid counts whatever the number of days on site.",
    homeArea: "Where you can go",
    homeAreaHint:
      "For hybrid or on-site work: the city you would go to work from, and how far around it. An offer farther away is set aside; one whose place is not precise enough is kept.",
    homeAreaOnly: "Without full remote, the offers are searched around this city on LinkedIn and in its country elsewhere, and only this area counts.",
    cityPlaceholder: "Type a city",
    radius: "Within",
    km: (km: number) => `${km} km`,
    homeAreaRequired: "Choose a city: the search needs it for hybrid or on-site work.",
    countries: "Offer location",
    countriesHint:
      "The countries the offers are searched in. An offer in another country that does not say it is remote is set aside. Europe stands for all its countries, World for every country.",
    countriesMax: (max: number) => `${max} countries at most: remove one to add another.`,
    residence: "Country you live in",
    residenceHint:
      "A remote offer reserved to residents of other countries (“100% remote from Poland”, “US only”) is set aside. One open to Europe or the whole world is kept when your country is part of it.",
    timeZones: "Time zones you can work in",
    timeZonesHint: "An offer that asks for the working hours of other time zones is set aside; one that says nothing about it is kept. Any time zone: no limit.",
    timeZonesFrom: "From",
    timeZonesTo: "to",
    timeZonesToLabel: "To",
    timeZonesAny: "Any time zone",
  },
  archive: {
    title: "Archive",
    archiveAfter: "Archive offers after",
    archiveAfterHint:
      "An offer found longer ago than this moves to Archived, whatever its status, except one you applied to: you archive it yourself. Every offer is deleted 30 days after its publication, except those you applied to.",
  },
  keywords: {
    loadFailed: "The keywords could not be loaded.",
    intro: "The sources that search by keyword run one search per keyword, in this order: drag a keyword by its handle to move it. Every change is saved at once.",
    lookback: "A new keyword makes the sources read the offers of the last 24 hours again at the next run.",
    count: (n: number, max: number) => (n === 0 ? "Keywords" : `${n} / ${max} keywords`),
    full: (max: number) => `${max} keywords at most: remove one to add another.`,
    add: "Add a keyword",
    addButton: "Add",
    move: (keyword: string) => `Move “${keyword}”`,
    roleDescription: "sortable",
    dragInstructions:
      "To move a keyword, press Space or Enter, move it with the up and down arrows, then press Space or Enter again to drop it, or Escape to cancel.",
    pickedUp: (keyword: string, position: number, total: number) => `“${keyword}” picked up, at position ${position} of ${total}.`,
    movedTo: (keyword: string, position: number, total: number) => `“${keyword}” moved to position ${position} of ${total}.`,
    droppedAt: (keyword: string, position: number, total: number) => `“${keyword}” dropped at position ${position} of ${total}.`,
    dragCancelled: (keyword: string) => `Move cancelled: “${keyword}” is back in its place.`,
    remove: (keyword: string) => `Remove “${keyword}”`,
    tooLong: "40 characters at most.",
    duplicate: "This keyword is already in the list.",
    // The AI's suggestions, shown in each list once asked for with the button at the top right.
    suggestions: "AI suggestions",
    suggestionsHint: "Nothing is saved: add the ones you keep.",
    suggestionsReady: "The AI’s suggestions are under each list.",
    generate: "Generate with AI",
    generating: "Generating…",
    regenerate: "Generate again",
    generateFailed: "The suggestions could not be generated.",
    keep: (keyword: string) => `Add “${keyword}”`,
    kept: "In your list",
  },
  settings: {
    loadFailed: "The settings could not be loaded.",
    dailyRun: "Daily run",
    dailyRunOn: (time: string) => `Every day at ${time}, even with the interface closed.`,
    dailyRunOff: "Off: only the runs you start take place.",
    dailyRunTime: "Time of the run",
    dailyRunTimeHint: (zone: string) =>
      `Time in ${zone.replaceAll("_", " ")}. One run a day: switched on or moved once today's time has passed, it first takes place tomorrow.`,
    timeZone: "Time zone",
    timeZoneHint: "Where you are: the time of the daily run and the offers marked new today follow it.",
    collection: "Collection",
    collectionHint: "Which new offers go on to be read in full.",
    relevance: "Minimum relevance",
    relevanceHint: "Each new offer is rated from 0 to 10 against what you look for; those rated below are set aside before being read in full.",
    models: "Models",
    modelsHint: "The model of each step, from OpenRouter's list, and the one tried when it fails.",
    modelsWarning:
      "A benchmark chose these models for good quality at a low cost. Another model can change a lot what each run costs, and which offers it keeps.",
    modelsUnavailable: "OpenRouter's list of models could not be loaded: the models stay as they are. Try again later.",
    model: "Model",
    fallback: "If it fails",
    modelSearch: "Search a model by name",
    modelNone: "No model matches.",
    modelRecommended: "Chosen by the benchmark",
    modelAll: "Every model on OpenRouter",
    modelPrices: (input: string, output: string) => `in ${input} · out ${output} per million tokens`,
    modelNotListed: "This model is not in OpenRouter's list.",
    modelList: "OpenRouter's models",
    modelUnset: "None",
    steps: {
      triage_summary: { label: "Learning from your triage", hint: "Sums up the offers you kept or dismissed, for the score." },
      relevance: { label: "Relevance sorting", hint: "Rates each new offer from its listing." },
      extract: { label: "Reading the offers", hint: "Reads the facts of each offer kept: rate, duration, work mode, language." },
      effort: { label: "Fixed-price work", hint: "Counts the days a fixed-price offer's work takes, to check its price against your minimum daily rate." },
      score: { label: "Score", hint: "Scores each offer against your profile." },
      search_keywords: { label: "Keyword proposals", hint: "Proposes keywords from your profile, when you ask." },
      profile_import: { label: "LinkedIn import", hint: "Reads your profile from a LinkedIn PDF." },
      application_draft: { label: "Application drafts", hint: "Writes the draft of an application to an offer, when you ask." },
    } as Record<string, { label: string; hint: string }>,
  },
  dataSection: {
    title: "Your data",
    description: "Delete offers to start again from a clean inbox, your profile kept, or delete everything to start again as on the first day.",
    runGoing: "A run is in progress: stop it, or wait for its end.",
  },
  deleteOffers: {
    button: "Delete offers",
    title: "Delete offers",
    description: "Tick what goes. Your profile, keywords, settings and the history of the runs stay.",
    choose: "The offers to delete",
    loadFailed: "The offers could not be counted. Close this window and try again.",
    warning: "The offers you have already sorted help rate the offers to come: deleting them loses that knowledge.",
    next: "Every site then starts again from a window you choose: the inbox lets you choose how far back the next run reads.",
    final: "This cannot be undone.",
    cancel: "Cancel",
    confirm: "Delete",
    failed: "Deleting the offers failed. Reload the page to see where things stand.",
  },
  freshStart: {
    title: "A fresh start",
    intro: "The next run starts afresh on every site: choose how far back it reads, and whether a run takes place every day.",
    start: "Start the run",
  },
  startAgain: {
    button: "Start again from zero",
    confirmTitle: "Delete everything and start again from zero?",
    goes: "Deleted: your profile and keywords, the settings, the offers and your decisions, the history of the runs and what the runs remembered.",
    stays: "Kept: the app's password and keys (in its .env file or its host's variables), and your time zone.",
    final: "This cannot be undone.",
    cancel: "Cancel",
    confirm: "Delete everything",
    failed: "Starting again failed. Reload the page to see where things stand.",
  },
  history: {
    loadFailed: "The history could not be loaded.",
    empty: "No run yet: the first one will show here.",
    period: (n: number) => (n === 1 ? "The last run" : `The last ${n} runs`),
    completed: "Completed",
    qualified: "Qualified offers",
    cost: "Cost",
    trigger: {
      scheduled: "Daily run",
      manual: "Started by hand",
    },
    state: {
      running: "In progress",
      completed: "Completed",
      failed: "Failed",
      skipped: "Skipped",
      stopped: "Stopped",
      interrupted: "Interrupted",
    },
    newOffers: "New offers",
    averageScore: "Average score",
    duration: "Duration",
    skippedBusy: "Another run of this profile was in progress: this one did not start.",
    stoppedNote:
      "You stopped this run before its end: the offers it had already shown you stayed, the rest of its work was not kept, and the next run looked at these offers again.",
    interruptedNote:
      "A restart cut this run short and it could not be picked up again: the offers it had already shown you stayed, the rest of its work was not kept, and the next run looks at these offers again.",
    failedBecause: (error: string) => `The run stopped on an error: ${error}`,
    run: "Run",
    triggerLabel: "Started",
    stateLabel: "State",
    details: "Details",
    bySource: "By source",
    byKeyword: "By keyword",
    keyword: "Keyword",
    keywordYieldHint:
      "Offers qualified / offers found, on each site; an offer found on several sites or by several keywords counts for each.",
    sourceYieldHint: "Offers qualified / offers found; an offer found on several sites counts for each.",
    // A run's failed sources read again: the run's figures include what they found and cost.
    reruns: "Failed sources run again",
    rerunsHint: "Their new offers and their cost count in this run's figures; its duration stays its own.",
  },
  pageError: {
    title: "This page could not be shown",
    explain: "The other pages stay reachable from the menu. The message below says what failed.",
    reload: "Reload the page",
  },
  onboarding: {
    title: "Welcome",
    intro:
      "Every day, IndiJobHunter reads the freelance missions of several sites, sets aside what does not match your profile and scores the rest. To begin, five steps: who you are, your search criteria, your keywords, the sites to read and your first run.",
    startFailed: "The profile could not be created. Try again.",
    step: (number: number, count: number) => `Step ${number} of ${count}`,
    profileStep: "Your profile",
    profileIntro: "Import your LinkedIn profile or fill it in by hand, check each field, then go to the next step.",
    fillByHand: "Fill in by hand",
    imported: "Your profile is filled in from LinkedIn: check each field, then go to the next step.",
    keywordsStep: "Your keywords",
    keywordsIntro: (max: number) =>
      `The AI proposes them from your profile: keep up to ${max} keyword${max === 1 ? "" : "s"}, those that speak to you most, and the words that set an offer aside that suit you.`,
    keywordsRequired: "Keep at least one keyword.",
    criteriaStep: "Your search criteria",
    criteriaIntro:
      "What you look for and avoid, your pay and where you work: the AI then proposes your keywords from it. Short of inspiration? No worries: everything can be changed later, and you will refine it as you see offers.",
    sourcesStep: "Your sources",
    sourcesIntro: "The sites your runs read: switch on those where your missions are posted. You can change them later, with their options, on the Sources page.",
    firstRunStep: "Your first run",
    firstRunIntro:
      "Choose how far back your first run reads and whether a run takes place every day, then start it: you find its offers sorted and scored in Offers. The next runs read only what is new.",
    firstRunWindow: "How far back it reads",
    firstRunDays: "Read back",
    firstRunDaysHint: "The offers published on each site in that time, a week at most.",
    dailyRunNote: "The daily run takes place only while the app runs: keep the computer or server that hosts it on, with Docker started. A day's run missed while it was off starts as soon as the app runs again that day.",
    startFirstRun: "Start the first run",
    next: "Go to the next step",
    back: "Previous step",
    readyTitle: "Your profile is ready",
    later: "Later",
  },
  sources: {
    section: "The sites the runs read",
    hint: "A source switched off is no longer read, neither by the daily run nor by those you start.",
    options: "Options",
    between: (minimum: string, maximum: string) => `Between ${minimum} and ${maximum}.`,
    remoteOnly: "Read only while you accept full remote.",
  },
  pages: {
    offers: "Offers",
    history: "History",
    profile: "Profile",
    keywords: "Keywords",
    criteria: "Search criteria",
    sources: "Sources",
    settings: "Settings",
    onboarding: "Welcome",
  },
  // The note where a keyword or a place is added, and the FAQ (`pages/faq-page.tsx`): the places
  // that tell how a run's cost adds up, in orders of magnitude.
  costNote: {
    keywords: "Each keyword is one more search on most sites, and one per place on LinkedIn: the more keywords, the more a run costs.",
    countries: "Each country or region is one more LinkedIn search for each keyword (and one on Himalayas, for a country): the more you add, the more a run costs.",
    firstRun: "Each day further back brings more offers to read: the more days, the more this first run costs.",
    link: "How the cost adds up",
  },
  faq: {
    title: "Questions and answers",
    intro: "How the search works, what it costs, and how to make it fit you.",
    questions: [
      {
        id: "cost",
        question: "Why does the cost grow so fast when I add keywords or places?",
        list: false,
        answer: [
          "Each run searches every keyword on the sites that search by keyword, and on LinkedIn once more for each place, a country or a region: 10 keywords in 3 places make 30 LinkedIn searches, and 10 on most other sites (Himalayas also searches each country; Codeur.com reads its feed whatever the keywords).",
          "Every new offer these searches bring, once the offers already seen, the duplicates and those your criteria set aside are left out, is then read and rated by the AI: that reading is what a run pays for. So keywords, places and sites multiply what a run finds, and its cost with it, as do the days a first run reads back.",
          "A broad keyword weighs much more than a precise one: a common word can bring a hundred offers a day where a precise term brings two.",
          "That is why a list holds 10 keywords and 5 places at most, and why a run never reads further back than a week.",
        ],
      },
      {
        id: "orders-of-magnitude",
        question: "How much does a run cost?",
        list: false,
        answer: [
          "A few cents: a day's run with about 10 keywords cost $0.05 to $0.09 with the default models, for about 500 offers read on the sites.",
          "The first run knows none of the offers yet: it reads the last day, or the days you chose if you started it from the last welcome step, a little more costly for the last day, up to about a dollar for a week. The first run after a change of your profile judges again the last day's offers your former profile set aside: a little more costly too.",
          "Even at the limits (10 keywords, 5 places, a week read back), the sites publish only so many offers: such a run stays around a dollar, and under ten if every offer passed every filter.",
          "The models chosen in Settings weigh as much as the volume: a costlier model can multiply the cost by 20 or more. Each run's cost is in History.",
        ],
      },
      {
        id: "run-duration",
        question: "How long does a run take?",
        list: false,
        answer: [
          "Usually 5 to 15 minutes, spent waiting on the sites more than on the AI: the sites are read side by side, but LinkedIn's full listings are opened one at a time, the longest part.",
          "You need not wait for its end: each offer reaches Offers as soon as it is scored, so you can sort the first ones while the run goes on.",
          "A first run, or the first after a change of your profile, has more offers to read: it knows none of them yet, or judges again those your former profile set aside, so it can take longer. So can a run after some days without one, which reads back to the last (a week at most).",
          "“Stop the run”, in the banner, ends it at its next step: the offers it already showed stay.",
        ],
      },
      {
        id: "few-offers",
        question: "Why are so few offers kept?",
        list: false,
        answer: [
          "On purpose: of the 500 or so offers a day's run reads with about 10 keywords, 10 to 35 usually reach Offers, the ones worth your time. About nine new offers in ten are set aside.",
          "A run sets aside, in turn: the offers already seen in earlier runs and the duplicates (the same offer on several sites, or found by several keywords); those your profile excludes from what their listing says (a word of their title, their language, work mode, place, contract, duration, rate or budget), which costs nothing; those that do not match what you look for; then, once read in full, those that miss one of your criteria, and those scored under 50.",
          "Each offer is scored out of 100, on four criteria that are the same for everyone: what you look for, your skills, the role and its level, how clear the offer is.",
          "An offer waiting to be sorted with a score under the lowest score shown, set in Offers beside the filters, is kept but hidden: lower that score to see it.",
          "History shows, under each run's Details, what each step kept and set aside, and what each site and keyword found and kept. If too few offers remain, look there for the step that sets most aside: a criterion stricter than you meant (a minimum rate, the work modes, the durations, the countries), or keywords too narrow.",
        ],
      },
      {
        id: "good-practices",
        question: "How do I get better offers, and fewer to pay for?",
        list: true,
        answer: [
          "As you sort your offers, add the words that keep coming back in the titles you dismiss to the title words that set an offer aside, on the Keywords page: an offer set aside by its title costs nothing.",
          "Describe precisely the missions you want and those you want to avoid, in Search criteria: the AI reads them to rate and score each offer.",
          "Prefer precise keywords to broad ones, and look in History at what each keyword found and kept: drop one that finds a lot and keeps nothing.",
          "Dismiss an offer with its reason, and a note when it helps: your choices of the last two weeks help score the next offers.",
          "Add a country, or keep a site switched on, for the offers you miss, not just in case: each one adds searches to every run.",
        ],
      },
      {
        id: "profile-change",
        question: "What happens when I change my profile or my criteria?",
        list: false,
        answer: [
          "The next run reads again, on every site, the offers of the last day, and judges again those your former profile had set aside: an offer that now fits comes back.",
          "The offers already in Offers keep their score: they are not judged again.",
          "A new keyword makes the sites that search by keyword read that day again too, for the offers only the new word finds.",
          "Such a run costs a little more than a daily one.",
        ],
      },
      {
        id: "missing-offer",
        question: "Why did an offer disappear from my list?",
        list: false,
        answer: [
          "Once sorted, an offer moves to the tab of its status: Interested, Applied or Dismissed.",
          "Some days after the run that found it (15 by default, from 1 to 15 in Settings), an offer moves to Archived, whatever its status, and keeps that status there; an offer you applied to moves there only when you archive it.",
          "Thirty days after its publication, an offer is deleted, except those you applied to.",
          "An offer waiting to be sorted is hidden while its score is under the lowest score shown, set in Offers beside the filters; and the filters show only the offers that match them: the Filters button is green while one is on; a search does too, while its field is open and the Search button green.",
        ],
      },
      {
        id: "source-error",
        question: "Why is a source in error?",
        list: false,
        answer: [
          "Its site refused the app for a while (too many requests, or an address it blocks), changed its pages so they can no longer be read, or was down. The run goes on with the other sources, and the next run tries this one again. The day of that run, the banner and History also offer to run it again sooner: it reads what it missed, and the run counts what it finds and costs.",
          "On a server, some sites refuse the address of a data centre: Upwork every time, LinkedIn by slowing it down. A proxy lets them through (below).",
          "An expired LinkedIn session does not fail the source: LinkedIn is then searched as a visitor, less precisely.",
          "A source in error run after run likely means its site changed: the app's logs say why, and an update of the app mends it.",
        ],
      },
      {
        id: "proxy-and-linkedin",
        question: "What are the proxy and the LinkedIn session for?",
        list: false,
        answer: [
          "The proxy: on a server, a site may refuse the requests of the data centre's address. With a proxy of yours (HTTP_PROXY in the app's .env file), a refused request goes out again through it, from another address. A residential proxy that changes its address at each request suits it best. It is paid by the traffic: a site's requests go through it once that site refused the app's address, then for the rest of the run, which on a server is every Upwork request. At home, on a laptop, it is rarely needed.",
          "The LinkedIn session: with your LinkedIn session in the app's .env file, LinkedIn's search states each offer's work mode, so the offers that do not fit yours are set aside before the AI reads them: more precise results, fewer offers to pay for. Without it, LinkedIn is searched as a visitor. LinkedIn's terms forbid automated collection: give it only if you accept that risk, or switch LinkedIn off in Sources.",
          "Both go in the app's .env file, never in the interface: the documentation says how.",
        ],
      },
      {
        id: "your-data",
        question: "Where does my data go?",
        list: false,
        answer: [
          "Your profile, your offers, your decisions and the settings stay in the app's database, on the machine that runs it: your computer or your server. The app sends nothing to its authors.",
          "To read and rate the offers, the AI receives each offer's text and what it needs of your profile (who you are, what you look for and avoid, and for the score your recent choices), through OpenRouter. So do, when you use them, the LinkedIn import (your PDF's whole text, contact details included, which the AI is asked to leave out of its answer), keyword generation (your profile and title words) and an application draft (who you are, what you look for, your note and the offer). The app asks only for model providers that keep nothing of these requests and never train on them.",
          "The sites receive only what their search needs: your keywords, and for some of them your places, the contracts or the work modes you accept. With your LinkedIn session, LinkedIn's searches are made as your account. With a proxy, its provider carries the requests that go through it.",
          "If the app's .env file turns on tracing to LangSmith (off by default), what the AI reads and answers during a run goes there too. At the foot of Settings, “Delete offers” deletes the offers you choose with what the runs remembered of them, and “Start again from zero” deletes everything the app holds about you.",
        ],
      },
    ],
  },
};

export type Messages = typeof messages;
