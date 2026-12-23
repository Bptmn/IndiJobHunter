import { Editor } from "@tiptap/core";
import { describe, expect, it } from "vitest";

import { draftExtensions, editorMarkdown, plainText } from "@/lib/draft-markdown";

const load = (markdown: string) => new Editor({ extensions: draftExtensions, content: markdown, contentType: "markdown" });

describe("the draft's editor", () => {
  it("reads the AI's Markdown, a single newline a line break, and writes it back in its own form", () => {
    const editor = load("Hello,\n\nI built **a triage agent** that *reads* tickets.\n\n- one\n- two\n\nBest regards,\nAlex Martin");
    expect(editor.getHTML()).toContain("<p>Best regards,<br>Alex Martin</p>");
    expect(load(editor.getMarkdown()).getHTML()).toBe(editor.getHTML());
    // Written back otherwise (the line break ends with two spaces), and the same at every turn.
    expect(editorMarkdown("Best regards,\nAlex")).toBe("Best regards,  \nAlex");
    expect(editorMarkdown(editorMarkdown("R&D in snake_case"))).toBe(editorMarkdown("R&D in snake_case"));
  });

  it("lets nothing of a link, an image or raw HTML through, only their text", () => {
    const editor = load('See [the site](javascript:alert(1)) <img src=x onerror="alert(1)"> <a href="https://example.com">here</a> <script>alert(1)</script>');
    const html = editor.getHTML();
    expect(html).not.toMatch(/<a|<img|<script|onerror|javascript:/);
    expect(editor.getText()).toContain("the site");
  });

  it("keeps a bare address and a placeholder as text, the same after the user saved an edit", () => {
    const written = "3. Examples: https://github.com/alex/agent_toolkit and https://example.com/a~b*c?x=1&y=2\n4. Rate: [your hourly rate]";
    const text = (markdown: string) => plainText(load(markdown).getJSON());
    expect(text(written)).toBe("3. Examples: https://github.com/alex/agent_toolkit and https://example.com/a~b*c?x=1&y=2\n4. Rate: [your hourly rate]");
    // Saved, read again and saved again: the escapes the editor writes never show.
    expect(text(editorMarkdown(editorMarkdown(written)))).toBe(text(written));
    expect(load(written).getHTML()).not.toContain("<a");
  });

  it("copies as plain text, a list's items on their lines and the formatting dropped", () => {
    const editor = load("Hello,\n\nI built **a triage agent**.\n\n- one\n- two\n\n3. three\n4. four\n\nBest regards,\nAlex Martin");
    expect(plainText(editor.getJSON())).toBe("Hello,\n\nI built a triage agent.\n\n- one\n- two\n\n3. three\n4. four\n\nBest regards,\nAlex Martin");
    // The kit's other blocks, which the AI is asked not to write, stay apart too.
    expect(plainText(load("# Title\n\n> A quote\n\n---\n\nThe end").getJSON())).toBe("Title\n\nA quote\n\n---\n\nThe end");
  });
});
