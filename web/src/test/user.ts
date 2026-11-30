/** What `GET /me` answers in the tests. */
import type { Schemas } from "@/api/client";

/** The signed-in user. */
export function user(changes: Partial<Schemas["User"]> = {}): Schemas["User"] {
  return { language: "en", ...changes };
}
