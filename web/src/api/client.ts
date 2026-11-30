/**
 * The typed client of the API: paths and bodies come from `schema.d.ts`, generated from the API's
 * OpenAPI schema (`npm run api:types`). The API is served behind the interface's address, under
 * `/api/` (the deployment's proxy, web/nginx/default.conf, and the development server's,
 * web/vite.config.ts), so every request carries the session's cookie by itself.
 */
import createClient, { type Middleware } from "openapi-fetch";

import type { components, paths } from "@/api/schema";
import { reportSignedOut } from "@/lib/session";

export type Schemas = components["schemas"];

export class ApiError extends Error {
  readonly status: number;
  /** For invalid parameters (`422`): every problem with the dotted path of its field. */
  readonly issues: Schemas["ConfigIssue"][];
  /** For a failed AI step (`502`): why the model provider refused the app's account, if it did. */
  readonly accountRefusal: Schemas["AccountRefusal"] | null;

  constructor(
    status: number,
    detail: string,
    issues: Schemas["ConfigIssue"][] = [],
    accountRefusal: Schemas["AccountRefusal"] | null = null,
  ) {
    super(detail);
    this.status = status;
    this.issues = issues;
    this.accountRefusal = accountRefusal;
  }
}

// Any refused session sends the interface back to the sign-in page, whatever the request.
const reportEndedSession: Middleware = {
  onResponse({ response }) {
    if (response.status === 401) reportSignedOut();
    return response;
  },
};

// Written out in full from the page's own address: a fetch outside a browser (the tests) takes
// absolute addresses only.
export const api = createClient<paths>({ baseUrl: `${window.location.origin}/api` });
api.use(reportEndedSession);

// The reasons a model provider refuses the app's account, as the API names them: a reason the API
// adds fails the typecheck until it is listed here.
const ACCOUNT_REFUSALS: Record<Schemas["AccountRefusal"], true> = { model_key_refused: true, model_credits_exhausted: true };

function isAccountRefusal(value: unknown): value is Schemas["AccountRefusal"] {
  return typeof value === "string" && Object.hasOwn(ACCOUNT_REFUSALS, value);
}

/** The refusal of an answer: its status, the API's message, for a `422` its problems, and for a
 * failed AI step the reason the model provider refused the app's account. */
function refusal(error: unknown, response: Response): ApiError {
  const body = typeof error === "object" && error !== null ? (error as Record<string, unknown>) : {};
  const detail = "detail" in body ? String(body.detail) : response.statusText;
  const issues = Array.isArray(body.issues) ? (body.issues as Schemas["ConfigIssue"][]) : [];
  const accountRefusal = isAccountRefusal(body.account_refusal) ? body.account_refusal : null;
  return new ApiError(response.status, detail, issues, accountRefusal);
}

/** The data of an API answer, or an `ApiError` with the API's message. */
export async function unwrap<T>(
  call: Promise<{ data?: T; error?: unknown; response: Response }>,
): Promise<T> {
  const { data, error, response } = await call;
  if (error !== undefined || data === undefined) throw refusal(error, response);
  return data;
}

/** An answer without a body (`204`): nothing once accepted, or an `ApiError` with the API's message. */
export async function expectNoContent(call: Promise<{ error?: unknown; response: Response }>): Promise<void> {
  const { error, response } = await call;
  if (!response.ok) throw refusal(error, response);
}
