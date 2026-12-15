import { Editor } from "@tiptap/core";
import { describe, expect, it } from "vitest";

import { draftExtensions, plainText } from "@/lib/draft-markdown";

const load = (markdown: string) => new Editor({ extensions: draftExtensions, content: markdown, contentType: "markdown" });

describe("the draft's editor", () => {
  it("keeps the AI's Markdown as it wrote it, a single newline a line break", () => {
    const editor = load("Hello,\n\nI built **a triage agent** that *reads* tickets.\n\n- one\n- two\n\nBest regards,\nAlex Martin");
    expect(editor.getHTML()).toContain("<p>Best regards,<br>Alex Martin</p>");
    expect(load(editor.getMarkdown()).getHTML()).toBe(editor.getHTML());
  });

  it("lets nothing of a link, an image or raw HTML through, only their text", () => {
    const editor = load('See [the site](javascript:alert(1)) <img src=x onerror="alert(1)"> <a href="https://example.com">here</a> <script>alert(1)</script>');
    const html = editor.getHTML();
    expect(html).not.toMatch(/<a|<img|<script|onerror|javascript:/);
    expect(editor.getText()).toContain("the site");
  });

  it("copies as plain text, a list's items on their lines and the formatting dropped", () => {
    const editor = load("Hello,\n\nI built **a triage agent**.\n\n- one\n- two\n\n3. three\n4. four\n\nBest regards,\nAlex Martin");
    expect(plainText(editor.getJSON())).toBe("Hello,\n\nI built a triage agent.\n\n- one\n- two\n\n3. three\n4. four\n\nBest regards,\nAlex Martin");
  });
});
