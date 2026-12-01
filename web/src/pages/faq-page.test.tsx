import { fireEvent, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { describe, expect, it } from "vitest";

import { en as messages } from "@/i18n/en";
import { fr } from "@/i18n/fr";
import { FaqPage } from "@/pages/faq-page";

const text = messages.faq;

function renderFaq() {
  render(
    <MemoryRouter initialEntries={["/faq"]}>
      <FaqPage />
    </MemoryRouter>,
  );
}

function answerOf(id: string): HTMLElement {
  const answer = document.getElementById(`${id}-answer`);
  if (!answer) throw new Error(`no answer for ${id}`);
  return answer;
}

function question(id: string): HTMLElement {
  return screen.getByRole("button", { name: text.questions.find((entry) => entry.id === id)?.question });
}

describe("the FAQ", () => {
  it("lists the questions as headings, their answers folded", () => {
    renderFaq();
    expect(screen.getByRole("heading", { level: 1, name: text.title })).toBeTruthy();
    const questions = screen.getAllByRole("heading", { level: 2 }).map((heading) => heading.textContent);
    expect(questions).toEqual(text.questions.map((entry) => entry.question));
    for (const entry of text.questions) {
      expect(question(entry.id).getAttribute("aria-expanded")).toBe("false");
      expect(question(entry.id).getAttribute("aria-controls")).toBe(answerOf(entry.id).id);
      expect(answerOf(entry.id).hidden).toBe(true);
    }
  });

  it("opens an answer when its question is clicked, and folds it again", () => {
    renderFaq();
    const entry = text.questions.find((candidate) => !candidate.list);
    if (!entry) throw new Error("no answer in paragraphs");
    fireEvent.click(question(entry.id));
    expect(question(entry.id).getAttribute("aria-expanded")).toBe("true");
    expect(answerOf(entry.id).hidden).toBe(false);
    expect(answerOf(entry.id).textContent).toBe(entry.answer.join(""));

    fireEvent.click(question(entry.id));
    expect(question(entry.id).getAttribute("aria-expanded")).toBe("false");
    expect(answerOf(entry.id).hidden).toBe(true);
  });

  it("reads the good practices as a list, one point an item", () => {
    renderFaq();
    const practices = text.questions.find((entry) => entry.list);
    if (!practices) throw new Error("no answer as a list");
    fireEvent.click(question(practices.id));
    expect(screen.getAllByRole("listitem").map((item) => item.textContent)).toEqual(practices.answer);
  });

  it("asks the same questions, in the same order, in French", () => {
    expect(fr.faq.questions.map((entry) => [entry.id, entry.list, entry.answer.length])).toEqual(
      text.questions.map((entry) => [entry.id, entry.list, entry.answer.length]),
    );
  });
});
