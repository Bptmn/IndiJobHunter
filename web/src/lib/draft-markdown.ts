/**
 * An application draft as rich text kept as Markdown, the format the AI writes it in and the API
 * stores (Tiptap with its Markdown extension): the editor's schema, the hook that binds an editor to
 * a draft, and the draft as plain text for the sites that take no formatting. The editor's
 * toolbar and text area are in `pages/offers/draft-editor.tsx`.
 *
 * The draft's text comes from the AI, which read the offer's text, untrusted: it only ever reaches
 * the page through the editor's schema, which holds paragraphs, line breaks, lists, bold, italics
 * and the other nodes of Tiptap's starter kit but no link nor image. Markdown or HTML the schema
 * does not hold keeps its text, or is dropped, and nothing of it runs.
 */
import type { JSONContent } from "@tiptap/core";
import { Markdown } from "@tiptap/markdown";
import { useEditor } from "@tiptap/react";
import StarterKit from "@tiptap/starter-kit";
import { useEffect } from "react";

import { messages } from "@/messages";

/** The editor's schema: the starter kit without links, which an offer's text could plant. A node
 * the schema did not know would empty the whole draft, so the kit's other nodes stay, though the
 * toolbar offers only what a message needs. A single newline is a line break, as in the drafts the
 * AI wrote before they were formatted, so a signature keeps its lines. */
export const draftExtensions = [StarterKit.configure({ link: false }), Markdown.configure({ markedOptions: { gfm: true, breaks: true } })];

/**
 * The draft as plain text, for the sites whose form takes no formatting: paragraphs apart, a list's
 * items on their own lines with their marker, the formatting dropped.
 */
export function plainText(doc: JSONContent): string {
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
    if (node.content?.some((child) => child.type === "paragraph" || child.type?.endsWith("List"))) {
      return node.content.map(block).join("\n\n");
    }
    return inline(node);
  };
  return block(doc).trim();
}

/** The editor, bound to the draft's Markdown; `editable` is off while a new draft is written. */
export function useDraftEditor(markdown: string, editable: boolean, onChange: (markdown: string) => void) {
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
    onUpdate: ({ editor: updated }) => onChange(updated.getMarkdown()),
  });
  useEffect(() => {
    editor.setEditable(editable);
  }, [editor, editable]);
  return editor;
}

