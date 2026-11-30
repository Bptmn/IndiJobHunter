/** The problems a `422` names, found by the dotted path of their field and said in the interface's
 * language. */
import type { Schemas } from "@/api/client";
import { currentMessages, type Messages } from "@/i18n";

type Issue = Schemas["ConfigIssue"];

// The page that holds each part of the profile and of the settings, by its first name in the
// API's path: a problem found outside the page being saved is fixed there.
const PAGES_OF_FIELDS: Record<string, keyof Messages["pages"]> = {
  identity: "profile",
  looking_for: "criteria",
  avoid: "criteria",
  durations: "criteria",
  min_daily_rate: "criteria",
  min_project_budget: "criteria",
  work_mode: "criteria",
  title_exclusions: "keywords",
  sources: "sources",
  daily_run_enabled: "settings",
  daily_run_time: "settings",
  first_run_lookback_days: "settings",
  relevance_prefilter: "settings",
  min_score_shown: "settings",
  archive_after_days: "settings",
  models: "settings",
  language: "settings",
  time_zone: "settings",
};

/** The page that holds the field at `path`; null for a field no page shows. */
export function pageOfField(path: string): keyof Messages["pages"] | null {
  return PAGES_OF_FIELDS[path.split(".")[0]] ?? null;
}

/** Whether `field` is `path` or one of its parts (`scoring.criteria.0.id` is in `scoring`). */
export function isIn(field: string, path: string) {
  return field === path || field.startsWith(`${path}.`);
}

/** The messages of the problems at `path` and inside it. */
export function errorsAt(issues: Issue[], path: string): string[] {
  return issues.filter((issue) => isIn(issue.field, path)).map((issue) => currentMessages().form.issue(issue.message));
}
