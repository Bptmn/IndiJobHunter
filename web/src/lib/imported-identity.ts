import type { Schemas } from "@/api/client";

type IdentityFields = Pick<Schemas["ImportedIdentity"], "name" | "title" | "summary" | "skills" | "languages"> & {
  experiences?: Schemas["Experience"][];
};

/** The form's identity with what the import read; a field the profile does not tell keeps its value. */
export function withImported<T extends IdentityFields>(current: T, imported: Schemas["ImportedIdentity"]): T {
  const text = (value: string, fallback: string) => (value.trim() ? value : fallback);
  const list = <V,>(values: V[], fallback: V[]) => (values.length > 0 ? values : fallback);
  return {
    ...current,
    name: text(imported.name, current.name),
    title: text(imported.title, current.title),
    summary: text(imported.summary, current.summary),
    skills: list(imported.skills, current.skills),
    experiences: list(imported.experiences, current.experiences ?? []),
    languages: list(imported.languages, current.languages),
  };
}
