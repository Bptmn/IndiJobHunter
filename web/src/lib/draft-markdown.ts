/**
 * An application draft as rich text kept as Markdown, the format the AI writes it in and the API
 * stores (Tiptap with its Markdown extension): the editor's schema, the hook that binds an editor to
 * a draft, and the draft as plain text for the sites that take no formatting. The editor's
 * toolbar and text area are in `pages/offers/draft-editor.tsx`.
 *
 * The draft's text comes from the AI, which read the offer's text, untrusted: it only ever reaches
 * the page through the editor's schema, Tiptap's starter kit without its links: paragraphs, line
 * breaks, lists, bold and italics, and the kit's other text formats (headings, quotes, code), but no
 * link nor image. HTML is read through the schema too: a tag it holds becomes its format, another
 * keeps its text or is dropped, and nothing of it runs. A bare address (a link of the user's
 * profile the AI wrote out) is text too: GFM's autolinks are off, as one would take the escapes the
 * editor writes back (`my\_project`) for part of the address, which would then show them.
 */
import { Editor, type JSONContent } from "@tiptap/core";
import { Markdown } from "@tiptap/markdown";
import { useEditor } from "@tiptap/react";
import StarterKit from "@tiptap/starter-kit";
import { marked } from "marked";
import { useEffect, useRef } from "react";

import { messages } from "@/messages";

/** The editor's schema: the starter kit without links, which an offer's text could plant. A node
 * the schema did not know would empty the whole draft, so the kit's other nodes stay, though the
 * toolbar offers only what a message needs. A single newline is a line break, as in the drafts the
 * AI wrote before they were formatted, so a signature keeps its lines. */
export const draftExtensions = [StarterKit.configure({ link: false }), Markdown.configure({ marked: draftMarked(), markedOptions: { gfm: true, breaks: true } })];

/** The Markdown reader the editor uses, marked's shared one, which only the drafts' editor reads
 * with: its GFM autolinks off, a tokenizer that finds none, so a bare address stays text. */
function draftMarked(): typeof marked {
  marked.use({ tokenizer: { url: () => undefined } });
  return marked;
}

/** The draft's Markdown as the editor writes it back, which differs from the text it read (a line
 * break ends with two spaces, `&` and `_` are escaped...): what the user's changes are told from. */
export function editorMarkdown(markdown: string): string {
  const editor = new Editor({ extensions: draftExtensions, content: markdown, contentType: "markdown" });
  const written = editor.getMarkdown();
  editor.destroy();
  return written;
}

/**
 * The draft as plain text, for the sites whose form takes no formatting: blocks apart, a list's
 * items on their own lines with their marker, the formatting dropped.
 */
export function plainText(doc: JSONContent): string {
  const isInline = (node: JSONContent) => node.type === "text" || node.type === "hardBreak";
  const inline = (node: JSONContent): string =>
    node.type === "text" ? (node.text ?? "") : node.type === "hardBreak" ? "\n" : (node.content ?? []).map(inline).join("");
  const block = (node: JSONContent): string => {
    if (node.type === "bulletList" || node.type === "orderedList") {
      const start = (node.attrs?.start as number | undefined) ?? 1;
      return (node.content ?? [])
        .map((item, index) => {
          const marker = node.type === "bulletList" ? "- " : `${start + index}. `;
          return marker + (item.content ?? []).map(block).join("\n");
        })
        .join("\n");
    }
    if (node.type === "horizontalRule") return "---";
    // A block of blocks (the draft, a quote): each apart; a block of text (a paragraph, a heading,
    // code): its text.
    const children = node.content ?? [];
    if (children.length > 0 && !children.some(isInline)) {
      return children.map(block).filter(Boolean).join("\n\n");
    }
    return inline(node);
  };
  return block(doc).trim();
}

/** The editor, bound to the draft's Markdown; `editable` is off while a new draft is written. */
export function useDraftEditor(markdown: string, editable: boolean, onChange: (markdown: string) => void) {
  // The editor keeps the callback it was made with: it reads the latest one through this.
  const changed = useRef(onChange);
  useEffect(() => {
    changed.current = onChange;
  });
  const editor = useEditor({
    extensions: draftExtensions,
    content: markdown,
    contentType: "markdown",
    editable,
    editorProps: {
      attributes: {
        role: "textbox",
        "aria-multiline": "true",
        "aria-label": messages.offers.draft.text,
        class: "min-h-full text-base leading-relaxed outline-none",
      },
    },
    onUpdate: ({ editor: updated }) => changed.current(updated.getMarkdown()),
  });
  useEffect(() => {
    // Without an update: the text did not change, and an update would read as the user's change.
    editor.setEditable(editable, false);
  }, [editor, editable]);
  return editor;
}

