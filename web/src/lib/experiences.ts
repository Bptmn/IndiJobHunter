import type { Schemas } from "@/api/client";

/** Whether a position holds nothing yet: one left so is not one, and is not saved. */
export function isBlankExperience(experience: Schemas["Experience"]): boolean {
  return Object.values(experience).every((value) => !value?.trim());
}
