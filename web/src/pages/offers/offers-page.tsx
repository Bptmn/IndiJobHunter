/**
 * The inbox: how many offers wait, the latest run, the offers of a tab that pass the filters (best
 * score first, then newest), and the one selected, in full. A tab is a tracking status's current
 * offers, or the archive, whatever their status; the "To review" tab sets beside its filters the
 * lowest score shown, a setting kept with the others, which hides only offers left to review. The
 * tab, the filters and the offer selected are kept in the address, so a reload or a shared link
 * opens the same view. A search keeps the offers holding its words, in every tab (`offer-search.tsx`);
 * its words are in the address too, replaced at each key rather than added to the history.
 */
import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { useSearchParams } from "react-router";

import type { Schemas } from "@/api/client";
import { Page } from "@/components/page";
import { ProfileGate } from "@/components/profile-gate";
import { Button } from "@/components/ui/button";
import { useMediaQuery } from "@/hooks/use-media-query";
import { useIsMobile } from "@/hooks/use-mobile";
import { messages } from "@/messages";
import { chosenCount, readFilters, writeFilters, type InboxFilters } from "@/lib/inbox-filters";
import { useInbox, useLastRun, useMarkOpened, useStoredOffers } from "@/lib/queries";
import { INBOX_TABS, type InboxTab, type TrackingStatus } from "@/lib/tracking-status";
import { MAX_SEARCH_CHARS } from "@/lib/caps";
import { cn } from "@/lib/utils";
import { FreshStartPanel } from "@/pages/offers/fresh-start-panel";
import { InboxFiltersButton } from "@/pages/offers/inbox-filters";
import { MinScoreEmptyNote, MinScoreSlider } from "@/pages/offers/min-score-slider";
import { OfferDetail } from "@/pages/offers/offer-detail";
import { OfferRow } from "@/pages/offers/offer-row";
import { SearchField, SearchToggle } from "@/pages/offers/offer-search";
import { RunBanner } from "@/pages/offers/run-banner";

// Tailwind's `lg`: from this width the list and the detail sit side by side.
const SIDE_BY_SIDE = "(min-width: 64rem)";
// The address's name for the words searched.
const SEARCH_PARAM = "search";

function isInboxTab(value: string | null): value is InboxTab {
  return INBOX_TABS.includes(value as InboxTab);
}

/** The offers of the pages loaded, in order; a page read after the list changed may repeat one. */
function offersOf(pages: Schemas["Inbox"][]): Schemas["InboxOffer"][] {
  const seen = new Set<string>();
  return pages.flatMap((page) => page.offers).filter((offer) => !seen.has(offer.offer_id) && Boolean(seen.add(offer.offer_id)));
}

export function OffersPage() {
  return <ProfileGate title={messages.pages.offers}><Inbox /></ProfileGate>;
}

function Inbox() {
  const text = messages.offers;
  const phone = useIsMobile();
  const sideBySide = useMediaQuery(SIDE_BY_SIDE);
  const [params, setParams] = useSearchParams();
  const requested = params.get("status");
  const tab: InboxTab = isInboxTab(requested) ? requested : "to_review";
  const tabLabel = (shown: InboxTab) => (shown === "archived" ? text.archivedTab : messages.trackingStatus[shown]);
  const filters = readFilters(params);
  const selected = params.get("offer");
  // The words searched are the address's, as the tab and the filters are; cut to what the API takes,
  // so a link edited by hand never makes every read fail.
  const search = (params.get(SEARCH_PARAM) ?? "").slice(0, MAX_SEARCH_CHARS).trim();
  // The field holds the words as typed, spaces included, the address following a step behind.
  const [typed, setTyped] = useState(search);
  // Open while it holds words, so a reload or a link shows the search it applies.
  const [searchOpen, setSearchOpen] = useState(search !== "");
  const [searchOpenedHere, setSearchOpenedHere] = useState(false);
  const searchButton = useRef<HTMLButtonElement>(null);
  const searchInput = useRef<HTMLInputElement>(null);
  // The words this page wrote to the address since it last caught up with them: one of them coming
  // back is the page's own key, late; any other comes from elsewhere (the menu's Offers, the
  // browser's back), and the field follows it.
  const searchesWritten = useRef(new Set<string>());
  const lastSearchWritten = useRef(search);
  useEffect(() => {
    if (search === lastSearchWritten.current) {
      searchesWritten.current.clear();
      return;
    }
    if (searchesWritten.current.has(search)) return;
    searchesWritten.current.clear();
    lastSearchWritten.current = search;
    setTyped(search);
    setSearchOpen(search !== "");
  }, [search]);
  const inbox = useInbox(tab, filters, search);
  const markOpened = useMarkOpened();
  const offers = offersOf(inbox.data?.pages ?? []);
  // Every page carries the tabs' counts and the filters'; the latest one is the freshest.
  const lastPage = inbox.data?.pages.at(-1);
  const counts = lastPage?.counts;
  // No site read yet and no run going: the next run is a first run, given its days below the banner.
  const stored = useStoredOffers();
  const lastRun = useLastRun();
  const freshStart = stored.data?.first_run === true && lastRun.isSuccess && lastRun.data?.state !== "running";

  const show = (next: { tab?: InboxTab; filters?: InboxFilters; offer?: string | null }) => {
    const updated = next.filters ? writeFilters(params, next.filters) : new URLSearchParams(params);
    if (next.tab) updated.set("status", next.tab);
    if (next.offer === null) updated.delete("offer");
    else if (next.offer) updated.set("offer", next.offer);
    setParams(updated);
  };

  // Each key typed reads the list again, its first offer shown, as after a filter.
  const searchFor = (words: string) => {
    setTyped(words);
    const written = words.trim();
    searchesWritten.current.add(written);
    lastSearchWritten.current = written;
    const updated = new URLSearchParams(params);
    if (written) updated.set(SEARCH_PARAM, written);
    else updated.delete(SEARCH_PARAM);
    updated.delete("offer");
    setParams(updated, { replace: true });
  };
  // Closed, the field takes its search with it: no offer stays hidden by words out of sight.
  const toggleSearch = () => {
    if (searchOpen) {
      if (typed) searchFor("");
      setSearchOpen(false);
    } else {
      setSearchOpen(true);
      setSearchOpenedHere(true);
    }
  };
  const closeSearch = () => {
    setSearchOpen(false);
    searchButton.current?.focus();
  };

  // An offer that leaves this list: the next one is shown.
  const left = (offerId: string) => {
    const index = offers.findIndex((offer) => offer.offer_id === offerId);
    // The last offer loaded while the list holds more: the next one comes with the list read again,
    // where it takes the place of the one that left.
    if (index === offers.length - 1 && inbox.hasNextPage) {
      void inbox.refetch({ cancelRefetch: false }).then((result) => {
        const refreshed = offersOf(result.data?.pages ?? []).filter((offer) => offer.offer_id !== offerId);
        show({ offer: (refreshed[index] ?? refreshed.at(-1))?.offer_id ?? null });
      });
      return;
    }
    const next = offers[index + 1] ?? offers[index - 1];
    show({ offer: next && next.offer_id !== offerId ? next.offer_id : null });
  };
  // A decision moves the offer out of its status's list. In the archive an offer archived on its own
  // stays whatever its new status, unless it becomes an application, which is archived by hand only.
  // An application archived by hand may leave it too on a new status (when it is recent): the
  // refreshed list drops it, its detail staying open.
  const decided = (offerId: string, status: TrackingStatus) => {
    if (tab === "archived" ? status !== "applied" : status === tab) return;
    left(offerId);
  };

  // While another status or filter loads, the previous list stays, dimmed, and opens nothing.
  const stale = inbox.isPlaceholderData;
  const current = selected ?? (stale ? null : offers[0]?.offer_id) ?? null;

  // Side by side, the detail sticks to the window while the list scrolls, so an offer opened low in
  // the list shows where the user is; it scrolls on its own and opens at its top. On a phone the
  // detail replaces the list: it opens at the top of the page, the focus on its title, and going
  // back returns to the place in the list the user left, the focus on the offer just closed.
  const detail = useRef<HTMLDivElement>(null);
  const list = useRef<HTMLElement>(null);
  // "Show more" puts the focus on the first offer it brings, as the button it was on may go.
  const firstShownRow = useRef<number | null>(null);
  const showMore = () => {
    const loaded = offers.length;
    void inbox.fetchNextPage().then((result) => {
      if (!result.isError) firstShownRow.current = loaded;
    });
  };
  useEffect(() => {
    const row = firstShownRow.current;
    if (row === null || offers.length <= row) return;
    firstShownRow.current = null;
    list.current?.querySelectorAll<HTMLElement>("[data-offer-id]")[row]?.focus();
  });
  // On a phone the tabs scroll sideways: the current one is brought into view (Archived, the last, is
  // off-screen otherwise), without moving the page; again once the counts widen the tabs.
  const phoneTabs = useRef<HTMLDivElement>(null);
  const counted = counts !== undefined;
  useLayoutEffect(() => {
    phoneTabs.current?.querySelector('[aria-pressed="true"]')?.scrollIntoView?.({ block: "nearest", inline: "nearest" });
  }, [tab, phone, counted]);
  const listScroll = useRef(0);
  const selectedBefore = useRef(selected);
  const select = (offerId: string) => {
    listScroll.current = window.scrollY;
    show({ offer: offerId });
    // Clicked, a new offer is new no more; one only shown first in the detail stays new.
    if (offers.find((offer) => offer.offer_id === offerId)?.is_new) markOpened.mutate(offerId);
  };
  // The layout is read when the offer changes, not followed: a window crossing the width moves nothing.
  useLayoutEffect(() => {
    if (window.matchMedia(SIDE_BY_SIDE).matches) detail.current?.scrollTo({ top: 0 });
  }, [current]);
  // On a phone only an offer opened or closed moves the page: another status or filter, or a
  // refresh that puts another offer first, leaves the list where it is.
  useLayoutEffect(() => {
    const closed = selectedBefore.current;
    selectedBefore.current = selected;
    if (window.matchMedia(SIDE_BY_SIDE).matches) return;
    window.scrollTo({ top: selected ? 0 : listScroll.current });
    // The list was hidden, and the focus with it: it goes back to the row of the offer just closed,
    // or to the list when that offer left it (the last one decided).
    if (!selected && closed) {
      const rows = Array.from(list.current?.querySelectorAll<HTMLElement>("[data-offer-id]") ?? []);
      (rows.find((row) => row.dataset.offerId === closed) ?? list.current)?.focus({ preventScroll: true });
    }
  }, [selected]);
  // A search or a filter that finds nothing says nothing of the tab ("All reviewed" would be false):
  // the page's name instead, the list saying why it is empty.
  const narrowed = search !== "" || chosenCount(filters) > 0;
  const headline = counts && (counts[tab] > 0 || !narrowed) ? text.headline[tab](counts[tab]) : messages.pages.offers;

  // Below `lg` the detail replaces the list: an offer open there starts at the top of the screen,
  // the title, the latest run and the statuses left with the list.
  return (
    <Page title={headline} headerHiddenBelowLg={selected !== null}>
      <div className={cn("flex flex-col gap-6", selected && "hidden lg:flex")}>
        {/* A fresh start has its own button, which starts the run with the days chosen. */}
        <RunBanner canStart={!freshStart} />
        {freshStart && <FreshStartPanel />}
      </div>
      {/* On a phone the four statuses and the archive would wrap: tabs instead, scrolled sideways, with the same counts. */}
      {phone ? (
      <div
        ref={phoneTabs}
        role="group"
        aria-label={text.filters}
        className={cn("-mx-4 flex gap-1 overflow-x-auto border-b-[1.5px] border-border px-4 [scrollbar-width:none] [&::-webkit-scrollbar]:hidden", selected && "hidden")}
      >
        {INBOX_TABS.map((shown) => (
          <button
            key={shown}
            type="button"
            aria-pressed={shown === tab}
            onClick={() => show({ tab: shown, offer: null })}
            className={cn(
              "-mb-[1.5px] inline-flex h-12 shrink-0 items-center border-b-3 px-2.5 font-semibold whitespace-nowrap transition-colors outline-none focus-visible:ring-3 focus-visible:ring-ring/50 focus-visible:ring-inset",
              shown === tab ? "border-brand text-foreground" : "border-transparent text-muted-foreground hover:text-foreground",
            )}
          >
            {counts ? messages.trackingStatusCount(tabLabel(shown), counts[shown]) : tabLabel(shown)}
          </button>
        ))}
      </div>
      ) : (
      <div
        role="group"
        aria-label={text.filters}
        className={cn("inline-flex flex-wrap gap-1 self-start rounded-[26px] bg-card p-1", selected && "hidden lg:inline-flex")}
      >
        {INBOX_TABS.map((shown) => (
          <button
            key={shown}
            type="button"
            aria-pressed={shown === tab}
            onClick={() => show({ tab: shown, offer: null })}
            className={cn(
              "inline-flex h-10 items-center gap-2 rounded-full px-4 font-medium transition-colors outline-none focus-visible:ring-3 focus-visible:ring-ring/50",
              shown === tab ? "bg-primary text-primary-foreground" : "text-muted-foreground hover:bg-accent hover:text-foreground",
            )}
          >
            {tabLabel(shown)}
            <span className="tabular-nums opacity-70">{counts?.[shown] ?? ""}</span>
          </button>
        ))}
      </div>
      )}

      {/* A failed refresh keeps the list and the offer open on screen, its note being typed included. */}
      {!inbox.data && inbox.isError ? (
        <div className="flex flex-col items-start gap-3">
          <p className="text-muted-foreground">{text.loadFailed}</p>
          <Button variant="secondary" onClick={() => void inbox.refetch()}>
            {text.retry}
          </Button>
        </div>
      ) : (
        <div className="flex flex-col gap-6 lg:flex-row lg:items-start">
          <section
            ref={list}
            tabIndex={-1}
            aria-label={messages.pages.offers}
            aria-busy={stale}
            className={cn("@container flex flex-col gap-1 outline-none lg:w-[42%] lg:shrink-0", selected && "hidden lg:flex")}
          >
            {/* The filters, then, on To review only (the one tab it hides offers from), the lowest score
                shown, on every width. Saved, the score may hide the offer open: as a filter does, it
                shows the list's first again. Then Search, whose field opens under them. The list is a
                container, so Search and Filters show their icon alone when it is narrow, on one row. */}
            <div className="mb-2 flex flex-wrap items-center gap-2">
              <InboxFiltersButton
                filters={filters}
                counts={lastPage?.filter_counts}
                shown={counts?.[tab] ?? 0}
                onChange={(next) => show({ filters: next, offer: null })}
              />
              {tab === "to_review" && <MinScoreSlider onSaved={() => show({ offer: null })} />}
              <SearchToggle open={searchOpen} onToggle={toggleSearch} buttonRef={searchButton} />
            </div>
            {searchOpen && (
              <SearchField
                value={typed}
                placeholder={text.search.placeholder(tabLabel(tab))}
                focusOnOpen={searchOpenedHere}
                inputRef={searchInput}
                onChange={searchFor}
                onClose={closeSearch}
              />
            )}
            {offers.map((offer) => (
              <OfferRow
                stale={stale}
                key={offer.offer_id}
                offer={offer}
                selected={offer.offer_id === current}
                onSelect={() => select(offer.offer_id)}
              />
            ))}
            {/* 50 offers at a time: the next ones on demand, never the whole list at once. */}
            {inbox.hasNextPage && lastPage && (
              // Not while the list is read again: the next page would start from pages about to change.
              <Button variant="outline" className="mt-2 self-center" disabled={stale || inbox.isFetching} onClick={showMore}>
                {text.showMore(lastPage.total - offers.length)}
              </Button>
            )}
            {inbox.isFetchNextPageError && (
              <p role="alert" className="self-center text-sm text-destructive">
                {text.loadFailed}
              </p>
            )}
            {/* The data, not the status: after a failed refresh the status is an error, the list kept. */}
            {inbox.data && offers.length === 0 && (
              <>
                {search ? (
                  <div className="flex flex-col items-start gap-3 p-3">
                    <p className="text-muted-foreground">{text.search.empty(search)}</p>
                    {/* Its button goes once the list fills again: the focus goes to the field. */}
                    <Button
                      variant="outline"
                      onClick={() => {
                        searchFor("");
                        searchInput.current?.focus();
                      }}
                    >
                      {text.search.clear}
                    </Button>
                  </div>
                ) : (
                  <p className="p-3 text-muted-foreground">{chosenCount(filters) > 0 ? text.emptyFiltered : text.empty}</p>
                )}
                {/* The lowest score shown hides only offers left to review. */}
                {tab === "to_review" && <MinScoreEmptyNote onLowered={() => list.current?.focus()} />}
              </>
            )}
          </section>
          {current && (
            <div
              ref={detail}
              className={cn(
                "min-w-0 flex-1 lg:sticky lg:top-6 lg:max-h-[calc(100svh-3rem)] lg:overflow-y-auto lg:rounded-4xl",
                !selected && "hidden lg:block",
              )}
            >
              <OfferDetail
                offerId={current}
                focusTitle={selected !== null && !sideBySide}
                onBack={() => show({ offer: null })}
                onDecided={(status) => decided(current, status)}
                onArchived={() => left(current)}
              />
            </div>
          )}
        </div>
      )}
    </Page>
  );
}
