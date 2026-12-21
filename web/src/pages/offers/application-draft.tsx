/**
 * The application to one offer: the message to the client and a CV in English, each tailored to
 * the offer. The offer's detail shows a panel with a button for each, which opens a window over
 * the page on its tab. On the Message tab, on its left, what the AI reads, the user's optional
 * note and the button to write the draft; on its right, the draft in a rich text editor
 * (`draft-editor.tsx`, `lib/draft-markdown.ts`), saved with its button and copied to be sent from
 * the site. The CV tab has the same left side and the CV on its right (`tailored-cv.tsx`). The AI
 * writes each on the user's request only, from their profile against the offer's text, and the
 * API keeps it with the offer, the draft as Markdown. A new one replaces the one kept, so the window
 * asks first. What the offer asks that the profile does not state shows under the draft, for the
 * user to add if it is true.
 *
 * On a phone the window takes the whole screen and its two parts stack, the note first.
 */
import { Check, CircleHelp, Copy, FileText, FileUser, Sparkles, Star, UserRound } from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";

import type { Schemas } from "@/api/client";
import { fieldClasses } from "@/components/form";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogTitle } from "@/components/ui/dialog";
import { messages } from "@/messages";
import { MAX_DRAFT_CHARS, MAX_DRAFT_NOTE_CHARS } from "@/lib/caps";
import { useExplainIfDemo } from "@/lib/demo-unavailable";
import { errorText } from "@/lib/error-text";
import { editorMarkdown, plainText, useDraftEditor } from "@/lib/draft-markdown";
import { useApplicationDraftWriting, useSaveApplicationDraft, useWriteApplicationDraft } from "@/lib/queries";
import { cn } from "@/lib/utils";
import { Read, Step } from "@/pages/offers/application-steps";
import { DraftContent, DraftToolbar } from "@/pages/offers/draft-editor";
import { CvWindow } from "@/pages/offers/tailored-cv";

type Draft = Schemas["ApplicationDraft"];
type TailoredCv = Schemas["TailoredCv"];
type CvContent = Schemas["CvContent"];
/** The draft as the user changed it, and the draft kept it changed (its `updated_at`). */
type Edited = { markdown: string; of: string };
/** The CV as the user changed it, and the CV kept it changed. */
type EditedCv = { content: CvContent; of: string };
type Tab = "message" | "cv";

export function ApplicationDraft({ offerId, offerTitle, draft, cv }: { offerId: string; offerTitle: string; draft: Draft | null; cv: TailoredCv | null }) {
  const text = messages.offers.draft;
  const [open, setOpen] = useState(false);
  const [tab, setTab] = useState<Tab>("message");
  // The changes not saved yet outlive the window: closed and opened again on this offer, it shows
  // them. They belong to the draft they changed: a new draft written meanwhile, which the user agreed
  // would replace theirs, shows instead. The detail is keyed by the offer, so another offer starts
  // without them. The same holds for the CV.
  const [edited, setEdited] = useState<Edited | null>(null);
  const [editedCv, setEditedCv] = useState<EditedCv | null>(null);
  const openOn = (opened: Tab) => {
    setTab(opened);
    setOpen(true);
  };

  return (
    <section aria-labelledby="application-draft" className="flex flex-wrap items-center gap-3 rounded-3xl bg-brand-soft p-4">
      <div className="flex min-w-60 flex-1 flex-col gap-0.5">
        <h3 id="application-draft" className="font-semibold">
          {text.title}
        </h3>
        <p className="text-sm text-muted-foreground">{draft || cv ? text.entryKept : text.entry}</p>
      </div>
      <div className="flex flex-wrap gap-2">
        <Button onClick={() => openOn("message")}>
          {draft ? <FileText aria-hidden /> : <Sparkles aria-hidden />}
          {draft ? text.open : text.start}
        </Button>
        <Button variant="outline" onClick={() => openOn("cv")}>
          {cv ? <FileUser aria-hidden /> : <Sparkles aria-hidden />}
          {cv ? messages.offers.cv.open : messages.offers.cv.start}
        </Button>
      </div>
      <Dialog open={open} onOpenChange={setOpen}>
        <DialogContent
          className={cn(
            // The whole screen on a phone; a wide window from a tablet on, its two parts side by side.
            "h-dvh max-h-dvh w-full max-w-none gap-0 rounded-none p-0 md:p-0",
            "md:h-[min(52rem,calc(100dvh-4rem))] md:w-[calc(100%-4rem)] md:max-w-[78rem] md:rounded-4xl md:overflow-hidden",
          )}
        >
          <div className="flex min-h-0 flex-1 flex-col">
            <div className="flex flex-wrap items-end gap-x-6 gap-y-3 px-5 pt-5 pr-16 md:px-8 md:pt-7">
              <div className="flex min-w-0 flex-1 flex-col gap-1">
                <DialogTitle className="text-xl">{text.title}</DialogTitle>
                <DialogDescription>{offerTitle}</DialogDescription>
              </div>
              <Tabs tab={tab} onChange={setTab} />
            </div>
            {/* Both tabs stay mounted, the other one hidden, so a note typed, what was left out of
                the CV and a writing under way outlive a switch of tab while the window is open. */}
            <div role="tabpanel" id="application-message" aria-labelledby="application-tab-message" hidden={tab !== "message"} className="flex min-h-0 flex-1 flex-col">
              <DraftWindow
                offerId={offerId}
                draft={draft}
                edited={draft && edited?.of === draft.updated_at ? edited.markdown : null}
                onEdited={(markdown) => setEdited(draft && markdown !== null ? { markdown, of: draft.updated_at } : null)}
              />
            </div>
            <div role="tabpanel" id="application-cv" aria-labelledby="application-tab-cv" hidden={tab !== "cv"} className="flex min-h-0 flex-1 flex-col">
              <CvWindow
                offerId={offerId}
                cv={cv}
                edited={cv && editedCv?.of === cv.updated_at ? editedCv.content : null}
                onEdited={(content) => setEditedCv(cv && content !== null ? { content, of: cv.updated_at } : null)}
              />
            </div>
          </div>
        </DialogContent>
      </Dialog>
    </section>
  );
}

/** The window's two tabs, the message and the CV. */
function Tabs({ tab, onChange }: { tab: Tab; onChange: (tab: Tab) => void }) {
  const text = messages.offers.draft;
  const tabs: { id: Tab; label: string }[] = [
    { id: "message", label: text.tabMessage },
    { id: "cv", label: text.tabCv },
  ];
  return (
    <div role="tablist" aria-label={text.tabs} className="flex gap-1 rounded-full bg-muted p-1">
      {tabs.map(({ id, label }) => (
        <button
          key={id}
          id={`application-tab-${id}`}
          type="button"
          role="tab"
          aria-selected={tab === id}
          aria-controls={`application-${id}`}
          onClick={() => onChange(id)}
          className={cn(
            "h-9 rounded-full px-4 text-sm font-semibold outline-none focus-visible:ring-3 focus-visible:ring-ring/50",
            tab === id ? "bg-card shadow-sm" : "text-muted-foreground hover:text-foreground",
          )}
        >
          {label}
        </button>
      ))}
    </div>
  );
}

function DraftWindow({
  offerId,
  draft,
  edited,
  onEdited,
}: {
  offerId: string;
  draft: Draft | null;
  edited: string | null;
  onEdited: (markdown: string | null) => void;
}) {
  const text = messages.offers.draft;
  const write = useWriteApplicationDraft();
  const explainIfDemo = useExplainIfDemo();
  // The note goes with each draft asked for, and stays while the window is open.
  const [note, setNote] = useState("");
  // A draft written replaces the one kept: the user says so first.
  const [confirming, setConfirming] = useState(false);
  // How many drafts were written here: each new one shows in a fresh editor, the changes not saved
  // to the last one gone with it, as the user agreed.
  const [written, setWritten] = useState(0);
  // A draft asked for, then the window closed and opened again, is still being written, which
  // this window's mutation does not know.
  const writing = useApplicationDraftWriting(offerId);
  const ask = () => {
    setConfirming(false);
    write.mutate(
      { offerId, note },
      // The changes not saved belong to the draft replaced, so they are left behind with it.
      { onSuccess: () => setWritten((count) => count + 1) },
    );
  };
  // On a demo the window says why at once, before any question about the draft kept.
  const askOrConfirm = () => {
    if (explainIfDemo("applicationDraft")) return;
    if (draft) setConfirming(true);
    else ask();
  };

  return (
    <div className="grid min-h-0 flex-1 grid-rows-[auto_1fr] md:grid-cols-[23rem_1fr] md:grid-rows-1">
      <div className="flex flex-col gap-6 px-5 py-5 md:overflow-y-auto md:border-r md:border-border md:px-8">
        <Step number={1} title={text.readsTitle}>
          <p className="text-sm text-muted-foreground">{text.readsHint}</p>
          <ul className="flex flex-wrap gap-2 text-sm">
            <Read icon={<UserRound aria-hidden className="size-4" />}>{text.readsProfile}</Read>
            <Read icon={<FileText aria-hidden className="size-4" />}>{text.readsOffer}</Read>
            <Read icon={<Star aria-hidden className="size-4" />}>{text.readsScore}</Read>
          </ul>
        </Step>
        <Step number={2} title={text.note} labelFor="draft-note">
          <p className="text-sm text-muted-foreground">{text.noteHint}</p>
          <textarea
            id="draft-note"
            rows={3}
            maxLength={MAX_DRAFT_NOTE_CHARS}
            value={note}
            placeholder={text.notePlaceholder}
            onChange={(event) => setNote(event.target.value)}
            className={cn(fieldClasses, "resize-y py-3")}
          />
        </Step>
        <Step number={3} title={text.writeTitle}>
          {confirming ? (
            <div role="group" aria-labelledby="draft-replace" className="flex flex-col gap-2.5">
              <p id="draft-replace" className="font-medium">
                {text.replace}
              </p>
              <div className="flex flex-wrap gap-2">
                <Button onClick={ask}>{text.replaceConfirm}</Button>
                <Button variant="secondary" onClick={() => setConfirming(false)}>
                  {text.replaceCancel}
                </Button>
              </div>
            </div>
          ) : (
            <Button className="self-start" disabled={writing} onClick={askOrConfirm}>
              <Sparkles aria-hidden />
              {writing ? text.writing : draft ? text.writeAgain : text.write}
            </Button>
          )}
          {draft && !confirming && <p className="text-sm text-muted-foreground">{text.writeAgainHint}</p>}
          {write.isError && (
            // The API's message is English and for its logs: the interface says it in its own words.
            <p role="alert" className="text-sm font-semibold text-destructive">
              {errorText(write.error, text.writeFailed)}
            </p>
          )}
        </Step>
      </div>

      <div className="flex min-h-[28rem] flex-col border-t border-border md:min-h-0 md:border-t-0">
        {draft ? (
          <DraftPanel key={written} offerId={offerId} draft={draft} edited={edited} onEdited={onEdited} writing={writing} />
        ) : (
          <div className="flex flex-1 flex-col items-center justify-center gap-2 p-8 text-center text-muted-foreground">
            {writing ? <Sparkles aria-hidden className="size-5 animate-pulse text-brand" /> : <FileText aria-hidden className="size-5" />}
            <p>{writing ? text.writingHint : text.empty}</p>
          </div>
        )}
      </div>
    </div>
  );
}

/** The draft kept, in its editor: saved with its button, copied as it stands, saved or not. A
 * blank text saved forgets it. */
function DraftPanel({
  offerId,
  draft,
  edited,
  onEdited,
  writing,
}: {
  offerId: string;
  draft: Draft;
  edited: string | null;
  onEdited: (markdown: string | null) => void;
  writing: boolean;
}) {
  const text = messages.offers.draft;
  const saveDraft = useSaveApplicationDraft();
  // The text as the user changed it; null while it is the draft kept.
  const [value, setValue] = useState<string | null>(edited);
  const [saved, setSaved] = useState(false);
  const [failure, setFailure] = useState(false);
  const [copied, setCopied] = useState(false);
  const editor = useDraftEditor(edited ?? draft.text, !writing, (markdown) => {
    setValue(markdown);
    onEdited(markdown);
    setSaved(false);
    setCopied(false);
  });
  // The draft kept, as the editor writes it back, which is how the user's changes come: the two
  // are told apart in the same form.
  const kept = useMemo(() => editorMarkdown(draft.text), [draft.text]);
  const current = value ?? kept;
  const unsaved = current.trim() !== kept.trim();
  // The API takes the Markdown, which the formatting makes longer than the text shown.
  const over = current.trim().length - MAX_DRAFT_CHARS;

  // A draft kept that changed under the editor is a new one written while the window was closed
  // and opened again, which the user agreed would replace the one shown; or this window's own save,
  // already shown.
  const shownDraft = useRef(draft.updated_at);
  useEffect(() => {
    if (draft.updated_at === shownDraft.current) return;
    shownDraft.current = draft.updated_at;
    if (current.trim() !== kept.trim()) {
      editor.commands.setContent(draft.text, { contentType: "markdown", emitUpdate: false });
    }
    setValue(null);
  }, [draft.updated_at, draft.text, current, kept, editor]);

  const save = () => {
    setFailure(false);
    saveDraft.mutate(
      { offerId, text: current.trim() },
      {
        onSuccess: () => setSaved(true),
        onError: () => setFailure(true),
      },
    );
  };
  // The clipboard is offered only where the browser gives it (a page served over HTTPS, or localhost).
  const clipboard = typeof navigator !== "undefined" ? navigator.clipboard : undefined;
  const copy = () => {
    const plain = plainText(editor.getJSON());
    // The formatting goes with the text where the browser can carry it, for the sites whose form
    // keeps it; plain text otherwise, with each list item on its own line.
    const copied =
      typeof ClipboardItem !== "undefined" && clipboard?.write
        ? clipboard.write([
            new ClipboardItem({
              "text/html": new Blob([editor.getHTML()], { type: "text/html" }),
              "text/plain": new Blob([plain], { type: "text/plain" }),
            }),
          ])
        : clipboard?.writeText(plain);
    // A browser that refuses the clipboard leaves the button as it was: the text is still there to select.
    copied?.then(
      () => setCopied(true),
      () => setCopied(false),
    );
  };
  const status =
    over > 0
      ? text.tooLong(over)
      : saveDraft.isPending
    ? text.saving
    : failure
      ? messages.form.saveFailed
      : unsaved
        ? text.unsaved
        : saved
          ? text.saved
          : text.keptHint;

  return (
    <>
      <div className="flex items-center gap-3 border-b border-border px-5 py-2 md:px-6">
        <DraftToolbar editor={editor} />
      </div>
      <div className="flex min-h-0 flex-1 flex-col gap-5 overflow-y-auto px-5 py-5 md:px-8">
        <DraftContent editor={editor} className={cn("flex-1", writing && "opacity-60")} />
        {draft.gaps.length > 0 && (
          <div className="flex flex-col gap-1.5 rounded-3xl bg-brand-soft p-4 text-sm">
            <p className="flex gap-2 font-medium">
              <CircleHelp aria-hidden className="mt-0.5 size-4 shrink-0 text-brand" />
              {text.gaps}
            </p>
            <ul className="list-disc pl-5 text-muted-foreground">
              {draft.gaps.map((gap) => (
                <li key={gap}>{gap}</li>
              ))}
            </ul>
          </div>
        )}
      </div>
      <div className="flex flex-wrap items-center gap-2 border-t border-border px-5 py-3 md:px-6">
        <p role="status" className={cn("mr-auto text-sm", failure || over > 0 ? "font-semibold text-destructive" : "text-muted-foreground")}>
          {status}
        </p>
        {clipboard && (
          <Button variant="outline" onClick={copy}>
            {copied ? <Check aria-hidden /> : <Copy aria-hidden />}
            {copied ? text.copied : text.copy}
          </Button>
        )}
        <Button disabled={!unsaved || over > 0 || saveDraft.isPending || writing} onClick={save}>
          {text.save}
        </Button>
      </div>
    </>
  );
}
