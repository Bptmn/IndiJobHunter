import { act, renderHook } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { followSystemTheme, useThemePreference } from "@/lib/theme";

/** A system theme the test switches: `matchMedia` answers it, and a switch fires `change`. */
function stubSystemTheme(dark: boolean) {
  const query = new EventTarget() as EventTarget & { matches: boolean; media: string };
  query.matches = dark;
  query.media = "(prefers-color-scheme: dark)";
  vi.stubGlobal("matchMedia", () => query);
  return (nextDark: boolean) => {
    query.matches = nextDark;
    query.dispatchEvent(new Event("change"));
  };
}

const isDark = () => document.documentElement.classList.contains("dark");

describe("the system theme", () => {
  let stop = () => {};
  afterEach(() => {
    stop();
    vi.restoreAllMocks();
    localStorage.clear();
    document.documentElement.classList.remove("dark");
    vi.unstubAllGlobals();
  });

  it("is followed on any page while the preference is the system's", () => {
    const switchSystem = stubSystemTheme(false);
    localStorage.setItem("indijobhunter.theme", "system");
    stop = followSystemTheme();

    switchSystem(true);
    expect(isDark()).toBe(true);
    switchSystem(false);
    expect(isDark()).toBe(false);
  });

  it("leaves a theme chosen while storage is blocked as it is", () => {
    const switchSystem = stubSystemTheme(false);
    stop = followSystemTheme();
    const { result } = renderHook(() => useThemePreference());
    const blocked = () => {
      throw new DOMException("storage blocked", "SecurityError");
    };
    const setItem = vi.spyOn(Storage.prototype, "setItem").mockImplementation(blocked);
    const getItem = vi.spyOn(Storage.prototype, "getItem").mockImplementation(blocked);

    act(() => result.current[1]("dark"));
    switchSystem(false);
    expect(isDark()).toBe(true);

    // Storage working again, the next choice is kept there and the system followed again.
    setItem.mockRestore();
    getItem.mockRestore();
    act(() => result.current[1]("system"));
    switchSystem(true);
    expect(isDark()).toBe(true);
    switchSystem(false);
    expect(isDark()).toBe(false);
  });

  it("leaves a theme the user chose as it is", () => {
    const switchSystem = stubSystemTheme(false);
    localStorage.setItem("indijobhunter.theme", "light");
    stop = followSystemTheme();

    switchSystem(true);
    expect(isDark()).toBe(false);
  });
});
