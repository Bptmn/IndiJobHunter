import { fireEvent, render, screen } from "@testing-library/react";
import { Link, MemoryRouter } from "react-router";
import { afterEach, describe, expect, it, vi } from "vitest";

import { en as messages } from "@/i18n/en";
import { fr } from "@/i18n/fr";
import { FaqPage } from "@/pages/faq-page";

const text = messages.faq;

function renderAt(path: string) {
  render(
    <MemoryRouter initialEntries={[path]}>
      <Link to="/faq#source-error">to an answer</Link>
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

afterEach(() => {
  vi.restoreAllMocks();
});

describe("the FAQ", () => {
  it("lists the questions as headings, their answers folded", () => {
    renderAt("/faq");
    expect(screen.getByRole("heading", { level: 1, name: text.title })).toBeTruthy();
    const questions = screen.getAllByRole("heading", { level: 2 }).map((heading) => heading.textContent);
    expect(questions).toEqual(text.questions.map((entry) => entry.question));
    for (const entry of text.questions) {
      expect(question(entry.id).getAttribute("aria-expanded")).toBe("false");
      expect(question(entry.id).getAttribute("aria-controls")).toBe(answerOf(entry.id).id);
      expect(answerOf(entry.id).hidden).toBe(true);
      expect(document.getElementById(entry.id)).toBeTruthy();
    }
  });

  it("opens an answer when its question is clicked, and folds it again", () => {
    renderAt("/faq");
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
    renderAt("/faq");
    const practices = text.questions.find((entry) => entry.list);
    if (!practices) throw new Error("no answer as a list");
    fireEvent.click(question(practices.id));
    expect(screen.getAllByRole("listitem").map((item) => item.textContent)).toEqual(practices.answer);
  });

  it("opens the answer a link names and brings it into view", () => {
    const scrolled: string[] = [];
    vi.spyOn(Element.prototype, "scrollIntoView").mockImplementation(function (this: Element) {
      scrolled.push(this.id);
    });
    renderAt("/faq#cost");
    expect(scrolled).toEqual(["cost"]);
    expect(text.questions.filter((entry) => !answerOf(entry.id).hidden).map((entry) => entry.id)).toEqual(["cost"]);

    // An anchor reached on the page already shown opens its answer too.
    fireEvent.click(screen.getByRole("link", { name: "to an answer" }));
    expect(scrolled).toEqual(["cost", "source-error"]);
    expect(answerOf("source-error").hidden).toBe(false);
  });

  it("asks the same questions, in the same order, in French", () => {
    expect(fr.faq.questions.map((entry) => [entry.id, entry.list, entry.answer.length])).toEqual(
      text.questions.map((entry) => [entry.id, entry.list, entry.answer.length]),
    );
  });
});
