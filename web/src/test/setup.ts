// Before every test file: the fake API in place of the network.
import { cleanup } from "@testing-library/react";
import { afterEach, vi } from "vitest";

import { reportSignedIn } from "@/lib/session";
import { resetFakeApi } from "@/test/fake-api";

// jsdom has no ResizeObserver nor fonts to wait for: Radix measures a tooltip or a slider with the
// one, an experience field measures its text with the one once the other is ready.
globalThis.ResizeObserver ??= class {
  observe() {}
  unobserve() {}
  disconnect() {}
};
Object.defineProperty(document, "fonts", { value: { ready: Promise.resolve() }, configurable: true });
// jsdom lays nothing out and only warns when a page scrolls itself to an offer or a step's top.
window.scrollTo = () => {};
Element.prototype.scrollIntoView = function scrollIntoView() {};
// jsdom has no media queries: a screen is wide unless a test says otherwise (vi.stubGlobal).
window.matchMedia ??= (query: string) =>
  ({ matches: false, media: query, addEventListener() {}, removeEventListener() {} }) as unknown as MediaQueryList;

afterEach(() => {
  // Without vitest's globals Testing Library does not unmount by itself: a screen left mounted
  // re-renders when a late answer arrives, after jsdom is gone ("window is not defined").
  cleanup();
  resetFakeApi();
  reportSignedIn(); // a test that ended the session leaves the next one signed in
  sessionStorage.clear();
  vi.clearAllMocks();
});
