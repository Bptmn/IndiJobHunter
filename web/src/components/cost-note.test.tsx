import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { CostNote } from "@/components/cost-note";
import { en as messages } from "@/i18n/en";

const costAnswer = messages.faq.questions.find((entry) => entry.id === "cost")?.answer ?? [];

describe("the cost note", () => {
  it("opens the FAQ's answer on the cost in place, never a link away", () => {
    render(<CostNote text={messages.costNote.keywords} />);
    expect(screen.getByText(messages.costNote.keywords)).toBeTruthy();
    expect(screen.queryByRole("link")).toBeNull();
    const button = screen.getByRole("button", { name: messages.costNote.link });
    expect(button.getAttribute("aria-expanded")).toBe("false");

    fireEvent.click(button);
    expect(button.getAttribute("aria-expanded")).toBe("true");
    const bubble = screen.getByRole("dialog", { name: messages.costNote.link });
    expect(costAnswer.length).toBeGreaterThan(0);
    for (const paragraph of costAnswer) expect(bubble.textContent).toContain(paragraph);

    fireEvent.keyDown(bubble, { key: "Escape" });
    expect(screen.queryByRole("dialog")).toBeNull();
  });
});
