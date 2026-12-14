/**
 * The draft of an application to one offer, in the offer's detail: the AI writes it on the user's
 * request only, from their profile against the offer's text, following an optional note of theirs,
 * and the API keeps it with the offer. The user changes it and saves it like the note, copies it to
 * send it themselves, or has a new one written, which asks first as it replaces theirs. What the
 * offer asks that the profile does not state shows under it, for the user to add if it is true.
 *
 * The draft is plain text in a text field: whatever the offer's text led the AI to write, nothing
 * of it is rendered as Markdown, HTML or a link.
 */
import { Check, CircleHelp, Copy, Sparkles } from "lucide-react";
import { useState } from "react";

import type { Schemas } from "@/api/client";
import { Field, fieldClasses, type FieldSave } from "@/components/form";
import { Button } from "@/components/ui/button";
import { messages } from "@/messages";
import { MAX_DRAFT_CHARS, MAX_DRAFT_NOTE_CHARS } from "@/lib/caps";
import { useExplainIfDemo } from "@/lib/demo-unavailable";
import { errorText } from "@/lib/error-text";
import { useApplicationDraftWriting, useSaveApplicationDraft, useWriteApplicationDraft } from "@/lib/queries";
import { cn } from "@/lib/utils";

export function ApplicationDraft({ offerId, draft }: { offerId: string; draft: Schemas["ApplicationDraft"] | null }) {
  const text = messages.offers.draft;
  const write = useWriteApplicationDraft();
  const explainIfDemo = useExplainIfDemo();
  // The note goes with each draft asked for, and stays while the user is on this offer.
  const [note, setNote] = useState("");
  // A draft written replaces the one kept: the user says so first.
  const [confirming, setConfirming] = useState(false);
  // How many drafts were written here: each new one shows in a fresh field, the changes not saved
  // to the last one gone with it, as the user agreed.
  const [written, setWritten] = useState(0);
  // The section is keyed by the offer: a draft asked for before the user opened another offer and
  // came back is still being written, which this instance's mutation does not know.
  const writing = useApplicationDraftWriting(offerId);
  const failed = write.isError;
  const ask = () => {
    setConfirming(false);
    write.mutate({ offerId, note }, { onSuccess: () => setWritten((count) => count + 1) });
  };
  // On a demo the window says why at once, before any question about the draft kept.
  const askOrConfirm = () => {
    if (explainIfDemo("applicationDraft")) return;
    if (draft) setConfirming(true);
    else ask();
  };

  return (
    <section aria-labelledby="application-draft" className="flex flex-col gap-4 border-t border-muted pt-5">
      <div className="flex flex-col gap-1">
        <h3 id="application-draft" className="font-semibold">
          {text.title}
        </h3>
        <p className="text-sm text-muted-foreground">{text.hint}</p>
      </div>

      {draft && <DraftText key={written} offerId={offerId} draft={draft} writing={writing} />}

      <Field id="draft-note" label={text.note} hint={text.noteHint}>
        <textarea
          id="draft-note"
          rows={2}
          maxLength={MAX_DRAFT_NOTE_CHARS}
          value={note}
          placeholder={text.notePlaceholder}
          onChange={(event) => setNote(event.target.value)}
          className={cn(fieldClasses, "resize-y py-3")}
        />
      </Field>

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
        <Button variant="secondary" className="self-start" disabled={writing} onClick={askOrConfirm}>
          <Sparkles aria-hidden />
          {writing ? text.writing : draft ? text.writeAgain : text.write}
        </Button>
      )}
      {failed && (
        // The API's message is English and for its logs: the interface says it in its own words.
        <p role="alert" className="text-sm font-semibold text-destructive">
          {errorText(write.error, text.writeFailed)}
        </p>
      )}
    </section>
  );
}

/** The draft kept, saved with its buttons once changed, then a discreet "Saved"; a blank text
 * saved forgets it. Copied as it stands in the field, saved or not. */
function DraftText({ offerId, draft, writing }: { offerId: string; draft: Schemas["ApplicationDraft"]; writing: boolean }) {
  const text = messages.offers.draft;
  const saveDraft = useSaveApplicationDraft();
  const [value, setValue] = useState(draft.text);
  // A draft kept that changed under the field (one written after the user left this offer and came
  // back) shows in it, unless the user is changing the text.
  const [shown, setShown] = useState(draft.text);
  if (draft.text !== shown) {
    setShown(draft.text);
    if (value === shown) setValue(draft.text);
  }
  const [saved, setSaved] = useState(false);
  const [failure, setFailure] = useState<string | null>(null);
  const [copied, setCopied] = useState(false);
  const change = (next: string) => {
    setValue(next);
    setSaved(false);
    setCopied(false);
  };
  const save: FieldSave = {
    saving: saveDraft.isPending,
    saved,
    failure,
    unsaved: value !== draft.text,
    onSave: () => {
      setFailure(null);
      saveDraft.mutate(
        { offerId, text: value },
        {
          // The API keeps the text without its spaces around: the field shows what it kept.
          onSuccess: (kept) => {
            if (kept) setValue(kept.text);
            setSaved(true);
          },
          onError: () => setFailure(messages.form.saveFailed),
        },
      );
    },
    onCancel: () => change(draft.text),
  };
  // The clipboard is offered only where the browser gives it (a page served over HTTPS, or localhost).
  const clipboard = typeof navigator !== "undefined" ? navigator.clipboard : undefined;
  const copy = () => {
    // A browser that refuses the clipboard leaves the button as it was: the text is still there to select.
    clipboard?.writeText(value).then(
      () => setCopied(true),
      () => setCopied(false),
    );
  };

  return (
    <div className="flex flex-col gap-3">
      <Field id="draft-text" label={text.text} hint={text.textHint} save={save}>
        <textarea
          id="draft-text"
          rows={10}
          maxLength={MAX_DRAFT_CHARS}
          value={value}
          // While a new draft is written, which will replace this one, a change would be lost.
          readOnly={writing}
          onChange={(event) => change(event.target.value)}
          className={cn(fieldClasses, "resize-y py-3 leading-relaxed")}
        />
      </Field>
      {clipboard && (
        <Button variant="outline" className="self-start" onClick={copy}>
          {copied ? <Check aria-hidden /> : <Copy aria-hidden />}
          {copied ? text.copied : text.copy}
        </Button>
      )}
      {draft.gaps.length > 0 && (
        <div className="flex flex-col gap-1.5 rounded-3xl bg-muted/60 p-4 text-sm">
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
  );
}
