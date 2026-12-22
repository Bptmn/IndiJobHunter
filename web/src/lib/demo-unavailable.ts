/**
 * On a demo instance, what it does not offer says so: a button that would start a run, have the AI
 * read a profile, propose keywords or write an application draft or a CV, delete the shared data or turn the daily run on, and a link
 * to an invented offer's site, opens a window that says why instead of acting
 * (docs/interface.md, "Screens"). Each of those controls asks for it with
 * `useExplainIfDemo`; the window lives in the app's shell (components/demo-unavailable.tsx),
 * which alone reads whether the instance is a demo.
 */
import { createContext, useCallback, useContext, type MouseEvent } from "react";

/** What a demo does not offer, each explained in its own words. */
export type DemoUnavailable = "run" | "profileImport" | "keywordGeneration" | "deleteOffers" | "startAgain" | "dailyRun" | "offerLink" | "applicationDraft" | "tailoredCv";

/** Whether the instance is a demo, and how to open the window. Outside the shell (a component
 * tested on its own), no demo: every control acts. */
export const DemoUnavailableContext = createContext<{ demo: boolean; explain: (what: DemoUnavailable) => void }>({
  demo: false,
  explain: () => {},
});

/**
 * On a demo, explains why `what` is not offered and returns true, for the caller to do nothing
 * more; on an install of one's own, returns false and the caller acts.
 */
export function useExplainIfDemo(): (what: DemoUnavailable) => boolean {
  const { demo, explain } = useContext(DemoUnavailableContext);
  return useCallback(
    (what: DemoUnavailable) => {
      if (!demo) return false;
      explain(what);
      return true;
    },
    [demo, explain],
  );
}

/**
 * A demo's offers are invented, so a link to an offer's site explains it leads nowhere instead of
 * opening, whether clicked or middle-clicked into a new tab; on an install of one's own, it opens.
 */
export function useDemoLinkHandlers() {
  const explainIfDemo = useExplainIfDemo();
  const explainInstead = (event: MouseEvent<HTMLAnchorElement>) => {
    // A right click opens the browser's menu, left as it is.
    if (event.button > 1) return;
    if (explainIfDemo("offerLink")) event.preventDefault();
  };
  return { onClick: explainInstead, onAuxClick: explainInstead };
}
