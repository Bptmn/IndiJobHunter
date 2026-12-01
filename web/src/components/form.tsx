/**
 * The pieces the parameter forms are made of: a section, a labelled field with its hint, its
 * errors and its save state, and the inputs (text, number, a slider, a list of short terms, a list
 * of lines).
 * Fields are fills, like every surface; an invalid one gets a red ring. The forms save themselves
 * (`useAutoSave`): a free-text field with changes shows its Save and Cancel buttons under it.
 */
import { Check, Plus, X, type LucideIcon } from "lucide-react";
import { useId, useLayoutEffect, useRef, useState, type ReactNode } from "react";

import type { Schemas } from "@/api/client";
import { Button } from "@/components/ui/button";
import { Slider } from "@/components/ui/slider";
import { useMessages } from "@/i18n";
import { pageOfField } from "@/lib/issues";
import { cn } from "@/lib/utils";

// Off, the default track would vanish on the card: a visible one, larger to tap.
export const switchClasses = "scale-125 data-unchecked:bg-muted-foreground/45 dark:data-unchecked:bg-muted-foreground/45";

/** The look of every text field: filled, rounded, a ring on focus and when invalid. */
export const fieldClasses =
  "w-full rounded-2xl bg-muted px-4 outline-none focus-visible:ring-3 focus-visible:ring-ring/50 aria-invalid:ring-2 aria-invalid:ring-destructive/70";

export function FormSection({
  title,
  description,
  children,
}: {
  title: string;
  description?: string;
  children: ReactNode;
}) {
  const headingId = useId();
  return (
    <section aria-labelledby={headingId} className="flex flex-col gap-6 rounded-4xl bg-card p-5 md:p-7">
      <div className="flex flex-col gap-1">
        <h2 id={headingId} className="text-lg font-bold tracking-[-0.01em]">
          {title}
        </h2>
        {description && <p className="text-sm text-muted-foreground">{description}</p>}
      </div>
      {children}
    </section>
  );
}

/** Where a field's save stands, from `useAutoSave`. */
export type FieldSave = {
  saving: boolean;
  saved: boolean;
  /** Why its last save failed, when no problem shows on the field itself. */
  failure: string | null;
  /** A free-text field whose text differs from the saved one: its buttons show. */
  unsaved: boolean;
  onSave: () => void;
  onCancel: () => void;
};

/** A label, an optional hint, the input, its Save and Cancel buttons, then its errors and save state. */
export function Field({
  id,
  label,
  hint,
  hintIcon: HintIcon,
  errors = [],
  save,
  className,
  labelHidden = false,
  children,
}: {
  id: string;
  label: string;
  hint?: string;
  /** For a hint the user must not miss, what a field decides: drawn with this icon, in the text's colour. */
  hintIcon?: LucideIcon;
  errors?: string[];
  save?: FieldSave;
  className?: string;
  /** For a field alone in a section whose title already names it: read by screen readers only. */
  labelHidden?: boolean;
  children: ReactNode;
}) {
  const messages = useMessages();
  const text = messages.form;
  return (
    <div className={cn("flex flex-col gap-2", className)}>
      <label htmlFor={id} className={labelHidden ? "sr-only" : "font-semibold"}>
        {label}
      </label>
      {hint && (
        <p id={`${id}-hint`} className={cn("-mt-1 text-sm", HintIcon ? "flex gap-2 font-medium" : "text-muted-foreground")}>
          {HintIcon && <HintIcon aria-hidden className="mt-0.5 size-4 shrink-0 text-brand" />}
          {HintIcon ? <span>{hint}</span> : hint}
        </p>
      )}
      {children}
      {save?.unsaved && (
        <div className="flex flex-wrap gap-2">
          {/* While saving, its name is the "Saving…" it shows. */}
          <Button type="button" aria-label={save.saving ? undefined : text.saveField(label)} disabled={save.saving} onClick={save.onSave}>
            {save.saving ? text.saving : text.save}
          </Button>
          <Button type="button" variant="secondary" aria-label={text.cancelField(label)} disabled={save.saving} onClick={save.onCancel}>
            {text.reset}
          </Button>
        </div>
      )}
      {errors.map((error, index) => (
        // Two parts of a field (two lines of a list) can be refused with the same words.
        <p key={`${index} ${error}`} role="alert" className="text-sm text-destructive">
          {error}
        </p>
      ))}
      {save && <SaveStatus save={save} />}
    </div>
  );
}

/** The problems the API found outside the page's fields, under them, each after the name of the
 * page that holds its field (not the field's path, the API's own name for it). */
export function OtherIssues({ issues }: { issues: Schemas["ConfigIssue"][] }) {
  const messages = useMessages();
  return issues.map((issue) => {
    const page = pageOfField(issue.field);
    return (
      <p key={`${issue.field} ${issue.message}`} role="alert" className="px-2 text-sm text-destructive">
        {page && `${messages.pages[page]}${messages.ui.colon}`}
        {messages.form.issue(issue.message)}
      </p>
    );
  });
}

/** A discreet line: saving, saved, or why it was not (the value the user chose stays shown). */
export function SaveStatus({ save, className }: { save: FieldSave; className?: string }) {
  const messages = useMessages();
  if (save.failure) {
    return (
      <p role="alert" className={cn("text-sm text-destructive", className)}>
        {save.failure}
      </p>
    );
  }
  // A text being saved says it on its button.
  if (save.saving && !save.unsaved) {
    return (
      <p role="status" className={cn("text-sm text-muted-foreground", className)}>
        {messages.form.saving}
      </p>
    );
  }
  if (save.saved && !save.saving) {
    return (
      <p role="status" className={cn("inline-flex items-center gap-1.5 text-sm font-medium text-brand", className)}>
        <Check aria-hidden className="size-4" />
        {messages.form.saved}
      </p>
    );
  }
  return null;
}

/** A slider's value while it moves, and where its save stands: `onCommit` saves once released. */
export type SliderField = {
  value: number;
  onChange: (value: number) => void;
  onCommit: (value: number) => void;
  /** Its problems and its save; no save for a value kept on the page (the first run's days). */
  field: { errors: string[]; save?: FieldSave };
};

/**
 * A labelled slider between its bounds, written under it, with the value on its right
 * (`valueText`, then a smaller `suffix`). It saves once released, or moved with the keyboard, not at
 * each step of a drag.
 */
export function LabelledSlider({
  id,
  label,
  hint,
  min,
  max,
  step = 1,
  slider,
  valueText,
  suffix,
}: {
  id: string;
  label: string;
  hint: string;
  min: number;
  max: number;
  step?: number;
  slider: SliderField;
  valueText: (value: number) => string;
  suffix?: string;
}) {
  return (
    <Field id={id} label={label} hint={hint} errors={slider.field.errors} save={slider.field.save}>
      <div className="flex items-center gap-4 sm:max-w-md">
        <div className="flex flex-1 flex-col gap-1">
          <Slider
            min={min}
            max={max}
            step={step}
            value={[slider.value]}
            onValueChange={([next]) => next !== undefined && slider.onChange(next)}
            onValueCommit={([next]) => next !== undefined && slider.onCommit(next)}
            thumbProps={{ id, "aria-label": label, "aria-valuetext": valueText(slider.value), "aria-describedby": `${id}-hint` }}
            className="h-8"
          />
          <div aria-hidden className="flex justify-between text-sm text-muted-foreground">
            <span>{valueText(min)}</span>
            <span>{valueText(max)}</span>
          </div>
        </div>
        <span aria-hidden className="w-20 text-right text-lg font-bold whitespace-nowrap tabular-nums">
          {valueText(slider.value)}
          {suffix && <span className="text-sm font-medium text-muted-foreground">{suffix}</span>}
        </span>
      </div>
    </Field>
  );
}

type InputProps = { id: string; invalid?: boolean; hasHint?: boolean };

function describedBy(id: string, hasHint?: boolean) {
  return hasHint ? `${id}-hint` : undefined;
}

export function TextInput({
  id,
  invalid,
  hasHint,
  value,
  onChange,
  placeholder,
}: InputProps & { value: string; onChange: (value: string) => void; placeholder?: string }) {
  return (
    <input
      id={id}
      value={value}
      placeholder={placeholder}
      aria-invalid={invalid || undefined}
      aria-describedby={describedBy(id, hasHint)}
      onChange={(event) => onChange(event.target.value)}
      className={cn(fieldClasses, "h-12")}
    />
  );
}

export function TextArea({
  id,
  invalid,
  hasHint,
  value,
  onChange,
  rows = 3,
  placeholder,
}: InputProps & { value: string; onChange: (value: string) => void; rows?: number; placeholder?: string }) {
  return (
    <textarea
      id={id}
      rows={rows}
      value={value}
      placeholder={placeholder}
      aria-invalid={invalid || undefined}
      aria-describedby={describedBy(id, hasHint)}
      onChange={(event) => onChange(event.target.value)}
      // Grows with its text where the browser can, so a long summary reads without scrolling.
      className={cn(fieldClasses, "field-sizing-content resize-y py-3")}
    />
  );
}

/**
 * A number typed as text (a comma is a decimal point). What is typed stays as typed; the value
 * changes when the field is left or Enter is pressed, if it reads as a number; empty is `null`.
 */
export function NumberInput({
  id,
  invalid,
  hasHint,
  value,
  onChange,
  unit,
}: InputProps & { value: number | null | undefined; onChange: (value: number | null) => void; unit?: string }) {
  const messages = useMessages();
  const [text, setText] = useState(value == null ? "" : String(value));
  const [shown, setShown] = useState(value);
  // A change from outside (the saved value) replaces what is typed.
  if (value !== shown) {
    setShown(value);
    setText(value == null ? "" : String(value));
  }
  const trimmed = text.trim().replace(",", ".");
  const parsed = trimmed === "" ? null : Number(trimmed);
  const unreadable = parsed !== null && Number.isNaN(parsed);

  const commit = () => {
    if (unreadable || parsed === value) return;
    setShown(parsed);
    onChange(parsed);
  };

  return (
    <div className="flex w-full flex-col gap-2 sm:max-w-60">
      <div className="relative">
        <input
          id={id}
          inputMode="decimal"
          value={text}
          aria-invalid={invalid || unreadable || undefined}
          aria-describedby={describedBy(id, hasHint)}
          onChange={(event) => setText(event.target.value)}
          onBlur={commit}
          onKeyDown={(event) => {
            if (event.key === "Enter") {
              event.preventDefault();
              commit();
            }
          }}
          className={cn(fieldClasses, "h-12 tabular-nums", unit && "pr-14")}
        />
        {unit && (
          <span aria-hidden className="pointer-events-none absolute inset-y-0 right-4 flex items-center text-muted-foreground">
            {unit}
          </span>
        )}
      </div>
      {unreadable && (
        <p role="alert" className="text-sm text-destructive">
          {messages.form.notANumber}
        </p>
      )}
    </div>
  );
}

/** Short terms (skills, cities...) as chips; Enter adds the term typed, a chip's cross removes it. */
export function TermsInput({
  id,
  invalid,
  hasHint,
  values,
  onChange,
  placeholder,
}: InputProps & { values: string[]; onChange: (values: string[]) => void; placeholder?: string }) {
  const messages = useMessages();
  const [text, setText] = useState("");
  const add = () => {
    const term = text.trim();
    if (term && !values.some((value) => value.toLocaleLowerCase() === term.toLocaleLowerCase())) {
      onChange([...values, term]);
    }
    setText("");
  };

  return (
    <div
      className={cn(
        "flex flex-wrap items-center gap-1.5 rounded-2xl bg-muted p-1.5 focus-within:ring-3 focus-within:ring-ring/50",
        invalid && "ring-2 ring-destructive/70",
      )}
    >
      {values.map((value, index) => (
        // A long term wraps inside its chip; an 18 px radius is a pill on one line.
        <span
          key={value}
          className="inline-flex min-h-9 max-w-full items-center gap-0.5 rounded-[18px] bg-card py-1 pr-1 pl-3.5 text-[15px] leading-snug font-medium"
        >
          <span className="min-w-0 break-words">{value}</span>
          <button
            type="button"
            aria-label={messages.form.remove(value)}
            onClick={() => onChange(values.filter((_, other) => other !== index))}
            className="inline-flex size-7 shrink-0 items-center justify-center rounded-full text-muted-foreground outline-none hover:bg-accent hover:text-foreground focus-visible:ring-3 focus-visible:ring-ring/50"
          >
            <X aria-hidden className="size-4" />
          </button>
        </span>
      ))}
      <input
        id={id}
        value={text}
        placeholder={placeholder ?? messages.form.addTerm}
        aria-invalid={invalid || undefined}
        aria-describedby={describedBy(id, hasHint)}
        onChange={(event) => setText(event.target.value)}
        onKeyDown={(event) => {
          if (event.key === "Enter") {
            event.preventDefault();
            add();
          }
        }}
        onBlur={add}
        className="h-9 min-w-0 flex-1 basis-40 bg-transparent px-2.5 outline-none placeholder:text-muted-foreground"
      />
    </div>
  );
}

/**
 * Sentences (experiences, things to avoid), one field each, with a button to add one. A field grows
 * with its text; with `foldable`, a field longer than two lines shows them only, with "see more".
 */
export function LinesInput({
  id,
  invalid,
  hasHint,
  values,
  onChange,
  addLabel,
  foldable = false,
  multiline = false,
}: InputProps & { values: string[]; onChange: (values: string[]) => void; addLabel: string; foldable?: boolean; multiline?: boolean }) {
  const list = useRef<HTMLDivElement>(null);
  const add = () => {
    onChange([...values, ""]);
    // Once rendered, the new line takes the focus.
    requestAnimationFrame(() => [...(list.current?.querySelectorAll("textarea") ?? [])].at(-1)?.focus());
  };

  return (
    <div ref={list} className="flex flex-col gap-2">
      {values.map((value, index) => (
        <LineField
          // Lines have no id and may repeat: keyed by position and count, adding or removing one
          // remounts the fields, so a line's folded state never passes to its neighbour.
          key={`${index}/${values.length}`}
          id={index === 0 ? id : `${id}-${index}`}
          value={value}
          invalid={invalid}
          describedBy={describedBy(id, hasHint)}
          foldable={foldable}
          multiline={multiline}
          onChange={(line) => onChange(values.map((other, at) => (at === index ? line : other)))}
          onRemove={() => onChange(values.filter((_, at) => at !== index))}
        />
      ))}
      <Button type="button" variant="secondary" className="self-start" onClick={add} id={values.length === 0 ? id : undefined}>
        <Plus aria-hidden />
        {addLabel}
      </Button>
    </div>
  );
}

// Two lines of text, 24 px each.
const TWO_LINES = 48;

function LineField({
  id,
  value,
  invalid,
  describedBy,
  foldable,
  multiline,
  onChange,
  onRemove,
}: {
  id: string;
  value: string;
  invalid?: boolean;
  describedBy?: string;
  foldable: boolean;
  // An entry of several lines (an experience as LinkedIn gives it), its line breaks kept.
  multiline: boolean;
  onChange: (value: string) => void;
  onRemove: () => void;
}) {
  const messages = useMessages();
  const field = useRef<HTMLTextAreaElement>(null);
  const [unfolded, setUnfolded] = useState(false);
  const [long, setLong] = useState(false);
  const folded = foldable && long && !unfolded;

  // The field is as tall as its text, measured again when its width changes or the font arrives;
  // a sentence never holds a line break, an entry of several lines keeps its own.
  useLayoutEffect(() => {
    const element = field.current;
    if (!element) return;
    let mounted = true;
    const fit = () => {
      // A late call (the font arriving) on a field already replaced would measure nothing.
      if (!mounted) return;
      element.style.height = "auto";
      element.style.height = `${element.scrollHeight}px`;
      // The text alone, without the padding (larger while "see more" shows).
      const style = getComputedStyle(element);
      const text = element.scrollHeight - parseFloat(style.paddingTop) - parseFloat(style.paddingBottom);
      setLong(text > TWO_LINES + 1);
    };
    fit();
    let width = element.clientWidth;
    const observer = new ResizeObserver(() => {
      if (element.clientWidth === width) return;
      width = element.clientWidth;
      fit();
    });
    observer.observe(element);
    void document.fonts.ready.then(fit);
    return () => {
      mounted = false;
      observer.disconnect();
    };
  }, [value, folded]);

  return (
    <div className="flex items-start gap-2">
      {/* "See more" sits inside the field, bottom right, on a strip the text leaves free. */}
      <div className="relative min-w-0 flex-1">
        {folded ? (
          // Folded, the text is two lines to read; a click opens the field to edit it.
          <button
            type="button"
            id={id}
            aria-describedby={describedBy}
            onClick={() => {
              setUnfolded(true);
              requestAnimationFrame(() => field.current?.focus());
            }}
            className={cn(fieldClasses, "block pt-3 pb-9 text-left leading-6")}
          >
            <span className={cn("line-clamp-2", multiline && "whitespace-pre-line")}>{value}</span>
          </button>
        ) : (
          <textarea
            ref={field}
            id={id}
            rows={1}
            value={value}
            aria-invalid={invalid || undefined}
            aria-describedby={describedBy}
            onChange={(event) => onChange(multiline ? event.target.value : event.target.value.replace(/\s*\n\s*/g, " "))}
            onKeyDown={(event) => {
              if (event.key === "Enter" && !multiline) event.preventDefault();
            }}
            className={cn(fieldClasses, "block resize-none overflow-hidden pt-3 leading-6", foldable && long ? "pb-9" : "pb-3")}
          />
        )}
        {foldable && long && (
          <button
            type="button"
            onClick={() => setUnfolded(!unfolded)}
            className="absolute right-2 bottom-1.5 rounded-full px-2.5 py-1 text-sm font-semibold text-brand outline-none hover:bg-accent focus-visible:ring-3 focus-visible:ring-ring/50"
          >
            {unfolded ? messages.form.seeLess : messages.form.seeMore}
          </button>
        )}
      </div>
      <Button type="button" variant="ghost" size="icon" aria-label={messages.form.remove(value || messages.form.emptyLine)} onClick={onRemove}>
        <X aria-hidden />
      </Button>
    </div>
  );
}
