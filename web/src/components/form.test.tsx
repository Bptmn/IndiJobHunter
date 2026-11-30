import { render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { Field, OtherIssues } from "@/components/form";
import { en as messages } from "@/i18n/en";

afterEach(() => vi.restoreAllMocks());

describe("a field", () => {
  it("shows each of its problems, two in the same words included", () => {
    // Two experience lines refused with the same message, as one 422 can name them.
    const reported = vi.spyOn(console, "error").mockImplementation(() => {});
    render(
      <Field id="experiences" label="Experiences" errors={["Required.", "Required."]}>
        <input id="experiences" />
      </Field>,
    );

    expect(screen.getAllByRole("alert").map((alert) => alert.textContent)).toEqual(["Required.", "Required."]);
    // React reports two children with the same key on the console.
    expect(reported).not.toHaveBeenCalled();
  });
});

describe("the problems outside the page's fields", () => {
  it("say in plain words what is wrong and on which page, without the API's name of the field", () => {
    render(<OtherIssues issues={[{ field: "identity.languages.0", message: "Field required" }]} />);

    expect(screen.getByRole("alert").textContent).toBe(`${messages.pages.profile}${messages.ui.colon}Required.`);
  });
});
