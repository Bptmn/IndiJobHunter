/**
 * A form that saves itself, field by field (the author's rule of 2026-11-07). A control that is not
 * free text (a switch, a select, a chip added or removed, a number once typed) saves at once; a
 * free-text field keeps its new text in the form until the Save button under it. Either way the
 * save gets the last saved object with only that field's new value, for an API that saves each part
 * whole, and that field alone, for one that takes only what changes (the settings). Saves run one
 * after the other, so a quick second change never overwrites the first.
 *
 * Fields are named by their dotted path in the saved object (`identity.name`, `work_mode.accepted`;
 * the empty path is the whole object). During the onboarding (`saveTextsOnLeave`), a free text not
 * saved yet saves when the page goes, however the user leaves it (the browser's back, the menu),
 * so the step finds it again.
 */
import { useEffect, useRef, useState } from "react";

import { ApiError, type Schemas } from "@/api/client";
import type { FieldSave } from "@/components/form";
import { useMessages } from "@/i18n";
import { errorText } from "@/lib/error-text";
import { errorsAt, isIn } from "@/lib/issues";

type Issue = Schemas["ConfigIssue"];

/** The last save of a field: running, done, or refused (its error kept until the field saves). */
type Attempt = { state: "saving" } | { state: "saved" } | { state: "failed"; error: Error | null };

function valueAt(object: unknown, path: string): unknown {
  if (path === "") return object;
  return path.split(".").reduce<unknown>((value, key) => (value as Record<string, unknown> | undefined)?.[key], object);
}

function withValueAt<T>(object: T, path: string, value: unknown): T {
  if (path === "") return value as T;
  const [key, ...rest] = path.split(".");
  const record = (object ?? {}) as Record<string, unknown>;
  return { ...record, [key]: withValueAt(record[key], rest.join("."), value) } as T;
}

/** Why a save failed, when the field itself shows no problem (one elsewhere is listed apart). */
function refusalText(error: Error | null, fallback: string) {
  return error instanceof ApiError && error.issues.length > 0 ? fallback : errorText(error, fallback);
}

/** What a refusal keeps once another save went through: the problems of its own field, whose value
 * is still refused, not those found elsewhere, which that save sent valid. */
function ownRefusal(path: string, error: Error | null): Error | null {
  if (!(error instanceof ApiError)) return null;
  const own = error.issues.filter((issue) => isIn(issue.field, path));
  return own.length > 0 ? new ApiError(error.status, error.message, own) : null;
}

function same(a: unknown, b: unknown) {
  return JSON.stringify(a) === JSON.stringify(b);
}

export function useAutoSave<T>({
  saved,
  save,
  textFields = [],
  prepare = (value) => value,
  saveTextsOnLeave = false,
}: {
  /** The object as the API last answered it. */
  saved: T;
  /** Saves the object, whole or only the fields this save changes (nested as in the object), and
   * answers it as saved. */
  save: (value: T, changes: Record<string, unknown>) => Promise<T>;
  /** The paths of the free-text fields, saved by their button. */
  textFields?: string[];
  /** Cleans the object before it is sent (empty lines dropped...). */
  prepare?: (value: T) => T;
  /** Saves the free texts not saved yet when the page goes. */
  saveTextsOnLeave?: boolean;
}) {
  const messages = useMessages();
  const [draft, setDraft] = useState(saved);
  const [attempts, setAttempts] = useState<Record<string, Attempt>>({});
  // The base each save merges its field into, and the saves waiting their turn.
  const latest = useRef(saved);
  const queue = useRef<Promise<boolean>>(Promise.resolve(true));
  // The fields whose last save was refused, until they save or the user cancels their change.
  const refused = useRef(new Set<string>());
  // What the form holds, and the last value sent for each field, for a save as the page goes.
  const current = useRef(draft);
  const sent = useRef<Record<string, unknown>>({});
  useEffect(() => {
    latest.current = saved;
  }, [saved]);
  useEffect(() => {
    current.current = draft;
  }, [draft]);

  const isText = (path: string) => textFields.includes(path);

  /** Saves these fields' values, after the saves already waiting; true once saved. */
  const enqueue = (entries: [string, unknown][]): Promise<boolean> => {
    const paths = entries.map(([path]) => path);
    for (const [path, value] of entries) sent.current[path] = value;
    // Only the save in progress or just done says "saved": an older one's note goes.
    setAttempts((current) => ({
      ...Object.fromEntries(Object.entries(current).filter(([, attempt]) => attempt.state !== "saved")),
      ...Object.fromEntries(paths.map((path) => [path, { state: "saving" }])),
    }));
    const job = queue.current.then(async () => {
      const body = prepare(entries.reduce((object, [path, value]) => withValueAt(object, path, value), latest.current));
      const changes = entries.reduce<Record<string, unknown>>((object, [path, value]) => withValueAt(object, path, value), {});
      try {
        const next = await save(body, changes);
        latest.current = next;
        for (const path of paths) refused.current.delete(path);
        // The answer replaces what was sent, unless the field changed again meanwhile.
        setDraft((current) =>
          entries.reduce((object, [path, value]) => (same(valueAt(object, path), value) ? withValueAt(object, path, valueAt(next, path)) : object), current),
        );
        setAttempts((current) => ({
          // The object just saved is valid: an older refusal keeps its field unsaved and the
          // problems of its own value, not those it found elsewhere.
          ...Object.fromEntries(
            Object.entries(current)
              .filter(([, attempt]) => attempt.state !== "saved")
              .map(([path, attempt]) => [path, attempt.state === "failed" ? { state: "failed", error: ownRefusal(path, attempt.error) } : attempt]),
          ),
          ...Object.fromEntries(paths.map((path) => [path, { state: "saved" }])),
        }));
        return true;
      } catch (error) {
        for (const path of paths) refused.current.add(path);
        setAttempts((current) => ({ ...current, ...Object.fromEntries(paths.map((path) => [path, { state: "failed", error: error as Error }])) }));
        return false;
      }
    });
    queue.current = job;
    return job;
  };

  /** Changes fields: a free text stays in the form, the others save at once, together. */
  const changeMany = (entries: [string, unknown][]) => {
    setDraft((current) => entries.reduce((object, [path, value]) => withValueAt(object, path, value), current));
    const now = entries.filter(([path]) => !isText(path));
    if (now.length > 0) void enqueue(now);
  };
  const change = (path: string, value: unknown) => changeMany([[path, value]]);
  /** Changes a field in the form only (a slider being dragged), to save with `commit`. */
  const edit = (path: string, value: unknown) => setDraft((current) => withValueAt(current, path, value));
  const commit = (path: string, value: unknown) => {
    edit(path, value);
    return enqueue([[path, value]]);
  };

  const unsaved = (path: string) => !same(valueAt(draft, path), valueAt(saved, path));
  const unsavedTexts = textFields.filter(unsaved);
  /** Saves every free text not saved yet (the onboarding's "next" and "back"), after the saves
   * waiting; true once nothing is left refused (a refusal the user cancelled no longer counts). */
  const saveTexts = () =>
    unsavedTexts.length > 0
      ? enqueue(unsavedTexts.map((path) => [path, valueAt(draft, path)])).then((saved) => saved && refused.current.size === 0)
      : queue.current.then(() => refused.current.size === 0);

  // As the page goes: each free text that differs from its saved value and was not just sent.
  // The refs are read when the page goes, not when it came.
  useEffect(
    () => () => {
      if (!saveTextsOnLeave) return;
      const left = textFields.filter(
        (path) => !same(valueAt(current.current, path), valueAt(latest.current, path)) && !same(valueAt(current.current, path), sent.current[path]),
      );
      if (left.length > 0) void enqueue(left.map((path) => [path, valueAt(current.current, path)]));
    },
    // eslint-disable-next-line react-hooks/exhaustive-deps -- once, when the page goes
    [],
  );

  const failedErrors = Object.values(attempts).flatMap((attempt) => (attempt.state === "failed" && attempt.error ? [attempt.error] : []));
  const issues: Issue[] = failedErrors
    .flatMap((error) => (error instanceof ApiError ? error.issues : []))
    .filter((issue, index, all) => all.findIndex((other) => other.field === issue.field && other.message === issue.message) === index);

  /** What the field at `path` (or inside it) shows: its problems, its save state, its buttons. */
  const field = (path: string): { errors: string[]; save: FieldSave } => {
    const errors = errorsAt(issues, path);
    const own = Object.entries(attempts)
      .filter(([attemptPath]) => isIn(attemptPath, path))
      .map(([, attempt]) => attempt);
    const failed = own.find((attempt) => attempt.state === "failed");
    return {
      errors,
      save: {
        saving: own.some((attempt) => attempt.state === "saving"),
        saved: own.some((attempt) => attempt.state === "saved"),
        // A problem the API found on the field shows as its error; any other refusal is said here.
        failure: failed && errors.length === 0 ? refusalText(failed.error, messages.form.saveFailed) : null,
        unsaved: isText(path) && unsaved(path),
        onSave: () => void enqueue([[path, valueAt(draft, path)]]),
        onCancel: () => {
          refused.current.delete(path);
          edit(path, valueAt(saved, path));
          setAttempts((current) => Object.fromEntries(Object.entries(current).filter(([attemptPath]) => attemptPath !== path)));
        },
      },
    };
  };

  return {
    draft,
    change,
    changeMany,
    edit,
    commit,
    field,
    issues,
    saveTexts,
    /** A free text differs from its saved value: leaving the page would lose it. */
    hasUnsavedText: unsavedTexts.length > 0,
    saving: Object.values(attempts).some((attempt) => attempt.state === "saving"),
  };
}
