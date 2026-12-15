/**
 * The editor of an application draft: its toolbar (bold, italic, bulleted and numbered lists, undo
 * and redo) and its text area, drawn as the draft will read. The editor itself, its schema and its
 * Markdown are in `lib/draft-markdown.ts`.
 */
import type { Editor } from "@tiptap/core";
import { EditorContent, useEditorState } from "@tiptap/react";
import { Bold, Italic, List, ListOrdered, Redo2, Undo2, type LucideIcon } from "lucide-react";

import { messages } from "@/messages";
import { cn } from "@/lib/utils";

/** The formatting the toolbar offers, each button pressed while the selection has it. */
export function DraftToolbar({ editor }: { editor: Editor }) {
  const text = messages.offers.draft.toolbar;
  const state = useEditorState({
    editor,
    selector: ({ editor: current }) => ({
      bold: current.isActive("bold"),
      italic: current.isActive("italic"),
      bulletList: current.isActive("bulletList"),
      orderedList: current.isActive("orderedList"),
      canUndo: current.can().undo(),
      canRedo: current.can().redo(),
      editable: current.isEditable,
    }),
  });
  const chain = () => editor.chain().focus();
  return (
    <div role="toolbar" aria-label={text.label} className="flex flex-wrap items-center gap-1">
      <ToolButton icon={Bold} label={text.bold} pressed={state.bold} disabled={!state.editable} onClick={() => chain().toggleBold().run()} />
      <ToolButton icon={Italic} label={text.italic} pressed={state.italic} disabled={!state.editable} onClick={() => chain().toggleItalic().run()} />
      <span aria-hidden className="mx-1 h-5 w-px bg-border" />
      <ToolButton icon={List} label={text.bulletList} pressed={state.bulletList} disabled={!state.editable} onClick={() => chain().toggleBulletList().run()} />
      <ToolButton icon={ListOrdered} label={text.orderedList} pressed={state.orderedList} disabled={!state.editable} onClick={() => chain().toggleOrderedList().run()} />
      <span aria-hidden className="mx-1 h-5 w-px bg-border" />
      <ToolButton icon={Undo2} label={text.undo} disabled={!state.editable || !state.canUndo} onClick={() => chain().undo().run()} />
      <ToolButton icon={Redo2} label={text.redo} disabled={!state.editable || !state.canRedo} onClick={() => chain().redo().run()} />
    </div>
  );
}

function ToolButton({
  icon: Icon,
  label,
  pressed,
  disabled,
  onClick,
}: {
  icon: LucideIcon;
  label: string;
  pressed?: boolean;
  disabled?: boolean;
  onClick: () => void;
}) {
  return (
    <button
      type="button"
      aria-label={label}
      title={label}
      aria-pressed={pressed}
      disabled={disabled}
      // The selection stays in the text while a button is clicked.
      onMouseDown={(event) => event.preventDefault()}
      onClick={onClick}
      className={cn(
        "inline-flex size-10 items-center justify-center rounded-xl text-muted-foreground transition-colors hover:bg-muted hover:text-foreground disabled:pointer-events-none disabled:opacity-40",
        pressed && "bg-brand-soft text-brand hover:bg-brand-soft hover:text-brand",
      )}
    >
      <Icon aria-hidden className="size-4" />
    </button>
  );
}

/** The text area itself, with the lists, bold and italics drawn as the draft will read. */
export function DraftContent({ editor, className }: { editor: Editor; className?: string }) {
  return (
    <EditorContent
      editor={editor}
      className={cn(
        "[&_.ProseMirror]:flex [&_.ProseMirror]:flex-col [&_.ProseMirror]:gap-3",
        "[&_strong]:font-semibold [&_em]:italic [&_h1]:font-bold [&_h2]:font-bold [&_h3]:font-bold",
        "[&_ul]:list-disc [&_ul]:pl-6 [&_ol]:list-decimal [&_ol]:pl-6 [&_li]:my-1 [&_li::marker]:text-muted-foreground",
        "[&_blockquote]:border-l-2 [&_blockquote]:border-muted [&_blockquote]:pl-4",
        className,
      )}
    />
  );
}
