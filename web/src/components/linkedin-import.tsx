/**
 * "Import from LinkedIn": the user drops or picks the PDF LinkedIn exports from their profile, and
 * the analysis starts at once; the API reads it into the identity's fields, put to the service of
 * what the user looks for, and the form they fill takes them, for the user to check and save. A small
 * window says the analysis is running, since it takes a few seconds, then that it is done, and
 * closes itself a moment later: only then does the form take what was read.
 */
import { Dialog } from "radix-ui";
import { CircleCheck, FileText, FileUp, LoaderCircle, X } from "lucide-react";
import { useEffect, useEffectEvent, useRef, useState, type DragEvent } from "react";

import { ApiError, type Schemas } from "@/api/client";
import { Button } from "@/components/ui/button";
import { currentMessages, useMessages } from "@/i18n";
import { useExplainIfDemo } from "@/lib/demo-unavailable";
import { errorText } from "@/lib/error-text";
import { useImportLinkedinPdf } from "@/lib/queries";
import { cn } from "@/lib/utils";

// The API's limit: LinkedIn's export of a profile weighs about 100 kB.
const MAX_PDF_BYTES = 2_000_000;
// How long the window says the analysis is done before it closes.
const DONE_SHOWN_MS = 1500;

type FileProblem = "unreadable" | "tooLarge";

// What the import read: the identity, the country the profile is located in (null when it shows
// none) and a guess of the missions the user would want and avoid.
type OnImported = (imported: Schemas["ImportedProfile"]) => void;

export function LinkedinImport({ lookingFor, onImported }: { lookingFor: string; onImported: OnImported }) {
  const messages = useMessages();
  const text = messages.linkedinImport;
  const input = useRef<HTMLInputElement>(null);
  const read = useImportLinkedinPdf();
  const explainIfDemo = useExplainIfDemo();
  const [file, setFile] = useState<File | null>(null);
  const [problem, setProblem] = useState<FileProblem | null>(null);
  const [dragging, setDragging] = useState(false);
  // What was read, while the window says the analysis is done.
  const [finished, setFinished] = useState<Schemas["ImportedProfile"] | null>(null);
  const handOver = useEffectEvent((imported: Schemas["ImportedProfile"]) => onImported(imported));
  useEffect(() => {
    if (!finished) return;
    const closing = setTimeout(() => {
      setFinished(null);
      handOver(finished);
    }, DONE_SHOWN_MS);
    return () => clearTimeout(closing);
  }, [finished]);

  const take = (chosen: File | undefined) => {
    if (input.current) input.current.value = ""; // the same file can be chosen again
    if (!chosen) return;
    read.reset();
    const isPdf = chosen.type === "application/pdf" || chosen.name.toLowerCase().endsWith(".pdf");
    const found = !isPdf ? "unreadable" : chosen.size > MAX_PDF_BYTES ? "tooLarge" : null;
    setProblem(found);
    setFile(found ? null : chosen);
    // A file the API can take is analysed at once: there is nothing else to do with it.
    if (!found) read.mutate({ pdf: chosen, lookingFor }, { onSuccess: setFinished });
  };
  const drop = (event: DragEvent) => {
    event.preventDefault();
    setDragging(false);
    if (!explainIfDemo("profileImport")) take(event.dataTransfer.files[0]);
  };
  return (
    <div className="flex flex-col gap-3 rounded-3xl bg-muted/50 p-4">
      <ol className="flex list-decimal flex-col gap-1 pl-5 text-sm text-muted-foreground">
        {text.steps.map((step) => (
          <li key={step}>{step}</li>
        ))}
      </ol>
      <p className="text-xs text-muted-foreground">{text.privacy}</p>
      <input ref={input} type="file" accept="application/pdf,.pdf" className="hidden" onChange={(event) => take(event.target.files?.[0])} />
      <div
        onDragOver={(event) => {
          event.preventDefault();
          setDragging(true);
        }}
        onDragLeave={() => setDragging(false)}
        onDrop={drop}
        className={cn(
          "flex flex-col items-center gap-3 rounded-3xl border-2 border-dashed p-6 text-center transition-colors",
          dragging ? "border-brand bg-brand-soft" : "border-border bg-card",
        )}
      >
        {file ? (
          <p className="flex items-center gap-2 font-medium break-all">
            <FileText aria-hidden className="size-5 shrink-0 text-brand" />
            {file.name}
          </p>
        ) : (
          <p className="flex items-center gap-2 text-muted-foreground">
            <FileUp aria-hidden className="size-5 shrink-0" />
            {text.drop}
          </p>
        )}
        <Button type="button" variant="secondary" disabled={read.isPending} onClick={() => explainIfDemo("profileImport") || input.current?.click()}>
          {file ? text.change : text.choose}
        </Button>
      </div>
      {(problem || read.isError) && (
        <p role="alert" className="text-sm text-destructive">
          {problem ? text[problem] : importErrorText(read.error)}
        </p>
      )}
      <Dialog.Root open={read.isPending || finished !== null}>
        <Dialog.Portal>
          <Dialog.Overlay className="fixed inset-0 z-50 bg-black/30" />
          <Dialog.Content
            // It closes itself once the analysis is done: neither a key nor a click outside closes it.
            onEscapeKeyDown={(event) => event.preventDefault()}
            onPointerDownOutside={(event) => event.preventDefault()}
            className="fixed top-1/2 left-1/2 z-50 flex w-[calc(100%-2rem)] max-w-sm -translate-x-1/2 -translate-y-1/2 flex-col items-center gap-3 rounded-4xl bg-card p-8 text-center outline-none"
          >
            {finished ? (
              <>
                <CircleCheck aria-hidden className="size-8 text-brand" />
                <Dialog.Title className="text-lg font-bold">{text.analysed}</Dialog.Title>
                <Dialog.Description className="text-sm text-muted-foreground">{text.analysedNote}</Dialog.Description>
              </>
            ) : (
              <>
                <LoaderCircle aria-hidden className="size-8 animate-spin text-brand" />
                <Dialog.Title className="text-lg font-bold">{text.analysing}</Dialog.Title>
                <Dialog.Description className="text-sm text-muted-foreground">{text.analysingNote}</Dialog.Description>
              </>
            )}
          </Dialog.Content>
        </Dialog.Portal>
      </Dialog.Root>
    </div>
  );
}

/** The same import behind a button, in a window that closes once the fields are filled. */
export function LinkedinImportDialog({ lookingFor, onImported }: { lookingFor: string; onImported: OnImported }) {
  const messages = useMessages();
  const text = messages.linkedinImport;
  const [open, setOpen] = useState(false);
  const explainIfDemo = useExplainIfDemo();
  return (
    <Dialog.Root open={open} onOpenChange={(next) => (next && explainIfDemo("profileImport")) || setOpen(next)}>
      <Dialog.Trigger asChild>
        <Button type="button" variant="secondary">
          <FileUp aria-hidden />
          {text.reimport}
        </Button>
      </Dialog.Trigger>
      <Dialog.Portal>
        <Dialog.Overlay className="fixed inset-0 z-50 bg-black/30" />
        <Dialog.Content className="fixed top-1/2 left-1/2 z-50 flex max-h-[calc(100dvh-2rem)] w-[calc(100%-2rem)] max-w-lg -translate-x-1/2 -translate-y-1/2 flex-col gap-4 overflow-y-auto rounded-4xl bg-card p-5 outline-none md:p-7">
          <div className="flex items-start justify-between gap-4">
            <Dialog.Title className="text-lg font-bold">{text.dialogTitle}</Dialog.Title>
            <Dialog.Close asChild>
              <Button type="button" variant="secondary" size="icon" aria-label={messages.ui.close}>
                <X aria-hidden />
              </Button>
            </Dialog.Close>
          </div>
          <Dialog.Description className="text-sm text-muted-foreground">{text.dialogDescription}</Dialog.Description>
          <LinkedinImport
            lookingFor={lookingFor}
            onImported={(imported) => {
              onImported(imported);
              setOpen(false);
            }}
          />
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}

function importErrorText(error: Error | null): string {
  const text = currentMessages().linkedinImport;
  if (error instanceof ApiError && error.status === 400) return text.unreadable;
  if (error instanceof ApiError && error.status === 413) return text.tooLarge;
  return errorText(error, text.failed);
}
