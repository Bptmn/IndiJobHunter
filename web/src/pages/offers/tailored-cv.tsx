/**
 * The CV tailored to one offer, the application window's CV tab. On its left, what the AI reads,
 * the user's optional note and the button to write the CV, as for the message; on its right, the
 * CV kept with the offer: its page as the API draws it (Preview), or its parts to change (Edit),
 * saved with its button and downloaded as a PDF. The API keeps it on one page: what it left out for
 * that, when the AI wrote it or the user saved it, shows above the page. The name and the contact
 * come from the profile, so they are changed on the Profile page.
 */
import { CircleHelp, Download, FileText, FileUser, Sparkles, Star, Trash2, UserRound } from "lucide-react";
import { useState } from "react";

import type { Schemas } from "@/api/client";
import { Field, LinesInput, TermsInput, TextArea, TextInput, fieldClasses } from "@/components/form";
import { Button } from "@/components/ui/button";
import { messages } from "@/messages";
import { MAX_DRAFT_NOTE_CHARS } from "@/lib/caps";
import { useExplainIfDemo } from "@/lib/demo-unavailable";
import { errorText } from "@/lib/error-text";
import { useSaveTailoredCv, useTailoredCvWriting, useWriteTailoredCv } from "@/lib/queries";
import { cn } from "@/lib/utils";
import { Read, Step } from "@/pages/offers/application-steps";

type TailoredCv = Schemas["TailoredCv"];
type CvContent = Schemas["CvContent"];
type CvPosition = Schemas["CvPosition"];
type CvEarlierPosition = Schemas["CvEarlierPosition"];

export function CvWindow({
  offerId,
  cv,
  edited,
  onEdited,
}: {
  offerId: string;
  cv: TailoredCv | null;
  edited: CvContent | null;
  onEdited: (content: CvContent | null) => void;
}) {
  const draftText = messages.offers.draft;
  const text = messages.offers.cv;
  const write = useWriteTailoredCv();
  const explainIfDemo = useExplainIfDemo();
  const [note, setNote] = useState("");
  // A CV written replaces the one kept: the user says so first.
  const [confirming, setConfirming] = useState(false);
  // What the API left out for the CV to hold one page, the last time it was written or saved here.
  const [leftOut, setLeftOut] = useState<string[]>([]);
  const writing = useTailoredCvWriting(offerId);
  const ask = () => {
    setConfirming(false);
    write.mutate(
      { offerId, note },
      // The changes not saved belong to the CV replaced, so they are left behind with it.
      {
        onSuccess: (saved) => {
          onEdited(null);
          setLeftOut(saved.left_out);
        },
      },
    );
  };
  const askOrConfirm = () => {
    if (explainIfDemo("tailoredCv")) return;
    if (cv) setConfirming(true);
    else ask();
  };

  return (
    <div className="grid min-h-0 flex-1 grid-rows-[auto_1fr] md:grid-cols-[23rem_1fr] md:grid-rows-1">
      <div className="flex flex-col gap-6 px-5 py-5 md:overflow-y-auto md:border-r md:border-border md:px-8">
        <Step number={1} title={draftText.readsTitle}>
          <p className="text-sm text-muted-foreground">{text.readsHint}</p>
          <ul className="flex flex-wrap gap-2 text-sm">
            <Read icon={<UserRound aria-hidden className="size-4" />}>{draftText.readsProfile}</Read>
            <Read icon={<FileText aria-hidden className="size-4" />}>{draftText.readsOffer}</Read>
            <Read icon={<Star aria-hidden className="size-4" />}>{draftText.readsScore}</Read>
          </ul>
        </Step>
        <Step number={2} title={draftText.note} labelFor="cv-note">
          <p className="text-sm text-muted-foreground">{text.noteHint}</p>
          <textarea
            id="cv-note"
            rows={3}
            maxLength={MAX_DRAFT_NOTE_CHARS}
            value={note}
            placeholder={text.notePlaceholder}
            onChange={(event) => setNote(event.target.value)}
            className={cn(fieldClasses, "resize-y py-3")}
          />
        </Step>
        <Step number={3} title={draftText.writeTitle}>
          {confirming ? (
            <div role="group" aria-labelledby="cv-replace" className="flex flex-col gap-2.5">
              <p id="cv-replace" className="font-medium">
                {text.replace}
              </p>
              <div className="flex flex-wrap gap-2">
                <Button onClick={ask}>{draftText.replaceConfirm}</Button>
                <Button variant="secondary" onClick={() => setConfirming(false)}>
                  {draftText.replaceCancel}
                </Button>
              </div>
            </div>
          ) : (
            <Button className="self-start" disabled={writing} onClick={askOrConfirm}>
              <Sparkles aria-hidden />
              {writing ? text.writing : cv ? text.writeAgain : text.write}
            </Button>
          )}
          {cv && !confirming && <p className="text-sm text-muted-foreground">{text.writeAgainHint}</p>}
          {write.isError && (
            <p role="alert" className="text-sm font-semibold text-destructive">
              {errorText(write.error, text.writeFailed)}
            </p>
          )}
        </Step>
      </div>

      <div className="flex min-h-[28rem] flex-col border-t border-border md:min-h-0 md:border-t-0">
        {cv ? (
          <CvPanel offerId={offerId} cv={cv} edited={edited} onEdited={onEdited} writing={writing} leftOut={leftOut} onLeftOut={setLeftOut} />
        ) : (
          <div className="flex flex-1 flex-col items-center justify-center gap-2 p-8 text-center text-muted-foreground">
            {writing ? <Sparkles aria-hidden className="size-5 animate-pulse text-brand" /> : <FileUser aria-hidden className="size-5" />}
            <p>{writing ? text.writingHint : text.empty}</p>
          </div>
        )}
      </div>
    </div>
  );
}

/** The CV kept: its page, or its parts to change, saved with the button under them. */
function CvPanel({
  offerId,
  cv,
  edited,
  onEdited,
  writing,
  leftOut,
  onLeftOut,
}: {
  offerId: string;
  cv: TailoredCv;
  edited: CvContent | null;
  onEdited: (content: CvContent | null) => void;
  writing: boolean;
  leftOut: string[];
  onLeftOut: (leftOut: string[]) => void;
}) {
  const text = messages.offers.cv;
  const saveCv = useSaveTailoredCv();
  const [view, setView] = useState<"preview" | "edit">(edited ? "edit" : "preview");
  const [saved, setSaved] = useState(false);
  const [failure, setFailure] = useState<Error | null>(null);
  const content = edited ?? cv.content;
  const unsaved = edited !== null && JSON.stringify(edited) !== JSON.stringify(cv.content);
  const change = (patch: Partial<CvContent>) => {
    onEdited({ ...content, ...patch });
    setSaved(false);
  };

  const save = () => {
    setFailure(null);
    saveCv.mutate(
      { offerId, content: withoutBlankLines(content) },
      {
        onSuccess: (kept) => {
          onEdited(null);
          onLeftOut(kept?.left_out ?? []);
          setSaved(true);
        },
        onError: setFailure,
      },
    );
  };
  const status = saveCv.isPending
    ? text.saving
    : failure
      ? errorText(failure, messages.form.saveFailed)
      : unsaved
        ? text.unsaved
        : saved
          ? text.saved
          : text.keptHint;

  return (
    <>
      <div className="flex items-center gap-3 border-b border-border px-5 py-2 md:px-6">
        <div role="radiogroup" aria-label={text.views} className="flex gap-1 rounded-full bg-muted p-1">
          {(["preview", "edit"] as const).map((shown) => (
            <button
              key={shown}
              type="button"
              role="radio"
              aria-checked={view === shown}
              onClick={() => setView(shown)}
              className={cn(
                "h-8 rounded-full px-3.5 text-sm font-semibold outline-none focus-visible:ring-3 focus-visible:ring-ring/50",
                view === shown ? "bg-card shadow-sm" : "text-muted-foreground hover:text-foreground",
              )}
            >
              {text[shown]}
            </button>
          ))}
        </div>
      </div>
      <div className={cn("flex min-h-0 flex-1 flex-col gap-5 overflow-y-auto px-5 py-5 md:px-8", writing && "opacity-60")}>
        {leftOut.length > 0 && (
          <div className="flex flex-col gap-1.5 rounded-3xl bg-brand-soft p-4 text-sm">
            <p className="flex gap-2 font-medium">
              <CircleHelp aria-hidden className="mt-0.5 size-4 shrink-0 text-brand" />
              {text.leftOut}
            </p>
            <ul className="list-disc pl-5 text-muted-foreground">
              {leftOut.map((line, index) => (
                <li key={`${index} ${line}`}>{line}</li>
              ))}
            </ul>
          </div>
        )}
        {view === "preview" ? <CvPage offerId={offerId} version={cv.updated_at} /> : <CvFields content={content} onChange={change} />}
      </div>
      <div className="flex flex-wrap items-center gap-2 border-t border-border px-5 py-3 md:px-6">
        <p role="status" className={cn("mr-auto text-sm", failure ? "font-semibold text-destructive" : "text-muted-foreground")}>
          {status}
        </p>
        {/* The PDF is the CV kept: with changes not saved, the button waits for them to be. */}
        {unsaved ? (
          <Button variant="outline" disabled>
            <Download aria-hidden />
            {text.download}
          </Button>
        ) : (
          <Button variant="outline" asChild>
            <a href={cvAddress(offerId, "pdf", cv.updated_at)} download>
              <Download aria-hidden />
              {text.download}
            </a>
          </Button>
        )}
        <Button disabled={!unsaved || saveCv.isPending || writing} onClick={save}>
          {text.save}
        </Button>
      </div>
    </>
  );
}

/** Where the API draws the offer's CV; its version in the address, so a browser never shows an older one. */
function cvAddress(offerId: string, format: "pdf" | "png", version: string): string {
  return `/api/offers/${encodeURIComponent(offerId)}/cv.${format}?v=${encodeURIComponent(version)}`;
}

/** The CV's page as the API draws it, a sheet on the window's background. */
function CvPage({ offerId, version }: { offerId: string; version: string }) {
  const text = messages.offers.cv;
  const address = cvAddress(offerId, "png", version);
  // The address that failed: another version tries again.
  const [failed, setFailed] = useState<string | null>(null);
  if (failed === address) {
    return (
      <p role="alert" className="text-sm font-semibold text-destructive">
        {text.previewFailed}
      </p>
    );
  }
  return (
    <img
      src={address}
      alt={text.previewAlt}
      onError={() => setFailed(address)}
      // A4's proportions, so the page holds its place while it loads.
      className="mx-auto aspect-[210/297] w-full max-w-[44rem] rounded-xl border border-border bg-white shadow-sm"
    />
  );
}

/** A list's lines without the empty ones, which the API would refuse. */
function withoutBlankLines(content: CvContent): CvContent {
  const lines = (values: string[] | undefined) => (values ?? []).map((value) => value.trim()).filter(Boolean);
  return {
    ...content,
    positions: (content.positions ?? []).map((position) => ({ ...position, highlights: lines(position.highlights) })),
    earlier: (content.earlier ?? []).filter((position) => position.role.trim() !== ""),
    education: lines(content.education),
    certifications: lines(content.certifications),
  };
}

/** The CV's parts, each changed in place: its headline and summary, each position with its lines,
 * the positions on one line, the skills, the education, the certifications and the languages. */
function CvFields({ content, onChange }: { content: CvContent; onChange: (patch: Partial<CvContent>) => void }) {
  const text = messages.offers.cv;
  const positions = content.positions ?? [];
  const earlier = content.earlier ?? [];
  const changePosition = (index: number, patch: Partial<CvPosition>) =>
    onChange({ positions: positions.map((position, at) => (at === index ? { ...position, ...patch } : position)) });
  const changeEarlier = (index: number, patch: Partial<CvEarlierPosition>) =>
    onChange({ earlier: earlier.map((position, at) => (at === index ? { ...position, ...patch } : position)) });
  const toEarlier = (index: number) => {
    const { role, company, dates } = positions[index];
    onChange({ positions: positions.filter((_, at) => at !== index), earlier: [{ role, company, dates }, ...earlier] });
  };

  return (
    <div className="flex flex-col gap-6">
      <Field id="cv-headline" label={text.headline} hint={text.headlineHint}>
        <TextInput id="cv-headline" hasHint value={content.headline ?? ""} onChange={(headline) => onChange({ headline })} />
      </Field>
      <Field id="cv-summary" label={text.summary}>
        <TextArea id="cv-summary" rows={3} value={content.summary ?? ""} onChange={(summary) => onChange({ summary })} />
      </Field>

      <fieldset className="flex flex-col gap-3">
        <legend className="mb-2 font-semibold">{text.experience}</legend>
        {positions.map((position, index) => {
          const id = `cv-position-${index}`;
          return (
            // Positions have no id: keyed by position and count, as the lines of a list.
            <div key={`${index}/${positions.length}`} className="flex flex-col gap-3 rounded-3xl border border-border p-4">
              <div className="grid gap-3 sm:grid-cols-2">
                <SmallField id={`${id}-role`} label={text.role} value={position.role} onChange={(role) => changePosition(index, { role })} />
                <SmallField id={`${id}-company`} label={text.company} value={position.company ?? ""} onChange={(company) => changePosition(index, { company })} />
                <SmallField id={`${id}-location`} label={text.location} value={position.location ?? ""} onChange={(location) => changePosition(index, { location })} />
                <SmallField id={`${id}-dates`} label={text.dates} value={position.dates ?? ""} onChange={(dates) => changePosition(index, { dates })} />
              </div>
              <div className="flex flex-col gap-1.5">
                <label htmlFor={`${id}-highlights`} className="text-sm font-medium text-muted-foreground">
                  {text.highlights}
                </label>
                <LinesInput
                  id={`${id}-highlights`}
                  values={position.highlights ?? []}
                  addLabel={text.addHighlight}
                  onChange={(highlights) => changePosition(index, { highlights })}
                />
              </div>
              <div className="flex flex-wrap justify-end gap-2">
                <Button type="button" variant="ghost" onClick={() => toEarlier(index)}>
                  {text.toEarlier}
                </Button>
                <Button type="button" variant="ghost" onClick={() => onChange({ positions: positions.filter((_, at) => at !== index) })}>
                  <Trash2 aria-hidden />
                  {text.removePosition}
                </Button>
              </div>
            </div>
          );
        })}
      </fieldset>

      {earlier.length > 0 && (
        <fieldset className="flex flex-col gap-3">
          <legend className="mb-1 font-semibold">{text.earlier}</legend>
          <p className="-mt-1 text-sm text-muted-foreground">{text.earlierHint}</p>
          {earlier.map((position, index) => {
            const id = `cv-earlier-${index}`;
            return (
              <div key={`${index}/${earlier.length}`} className="grid items-end gap-3 sm:grid-cols-[1fr_1fr_9rem_auto]">
                <SmallField id={`${id}-role`} label={text.role} value={position.role} onChange={(role) => changeEarlier(index, { role })} />
                <SmallField id={`${id}-company`} label={text.company} value={position.company ?? ""} onChange={(company) => changeEarlier(index, { company })} />
                <SmallField id={`${id}-dates`} label={text.dates} value={position.dates ?? ""} onChange={(dates) => changeEarlier(index, { dates })} />
                <Button
                  type="button"
                  variant="ghost"
                  size="icon"
                  aria-label={messages.form.remove(position.role)}
                  className="mb-1.5"
                  onClick={() => onChange({ earlier: earlier.filter((_, at) => at !== index) })}
                >
                  <Trash2 aria-hidden />
                </Button>
              </div>
            );
          })}
        </fieldset>
      )}

      <Field id="cv-skills" label={text.skills}>
        <TermsInput id="cv-skills" values={content.skills ?? []} onChange={(skills) => onChange({ skills })} />
      </Field>
      <Field id="cv-education" label={text.education}>
        <LinesInput id="cv-education" values={content.education ?? []} addLabel={text.addEducation} onChange={(education) => onChange({ education })} />
      </Field>
      <Field id="cv-certifications" label={text.certifications}>
        <LinesInput
          id="cv-certifications"
          values={content.certifications ?? []}
          addLabel={text.addCertification}
          onChange={(certifications) => onChange({ certifications })}
        />
      </Field>
      <Field id="cv-languages" label={text.languages}>
        <TermsInput id="cv-languages" values={content.languages ?? []} onChange={(languages) => onChange({ languages })} />
      </Field>
    </div>
  );
}

function SmallField({ id, label, value, onChange }: { id: string; label: string; value: string; onChange: (value: string) => void }) {
  return (
    <div className="flex flex-col gap-1.5">
      <label htmlFor={id} className="text-sm font-medium text-muted-foreground">
        {label}
      </label>
      <TextInput id={id} value={value} onChange={onChange} />
    </div>
  );
}
