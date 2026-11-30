import { act, renderHook, waitFor } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { ApiError } from "@/api/client";
import { useAutoSave } from "@/hooks/use-auto-save";

type Profile = { summary: string; languages: string[] };

const saved: Profile = { summary: "", languages: ["en"] };

// The API refuses a language that is not a two-letter code, as it refuses "english".
async function save(profile: Profile): Promise<Profile> {
  const wrong = profile.languages.findIndex((language) => language.length !== 2);
  if (wrong >= 0) throw new ApiError(422, "invalid", [{ field: `languages.${wrong}`, message: "Use two-letter codes." }]);
  return profile;
}

describe("saving the texts before the next step", () => {
  it("answers false while another field stays refused, even when the texts save", async () => {
    const { result } = renderHook(() => useAutoSave({ saved, save, textFields: ["summary"] }));

    act(() => result.current.change("languages", ["en", "english"]));
    await waitFor(() => expect(result.current.field("languages").errors).toEqual(["Use two-letter codes."]));
    act(() => result.current.change("summary", "AI engineer"));

    let answer: boolean | undefined;
    await act(async () => {
      answer = await result.current.saveTexts();
    });
    expect(result.current.field("summary").save.saved).toBe(true);
    expect(answer).toBe(false);
    // The refused language keeps its reason, for the user to see what to fix.
    expect(result.current.field("languages").errors).toEqual(["Use two-letter codes."]);
  });
});
