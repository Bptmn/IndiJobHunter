/**
 * A fake API for the tests: every request the client sends lands here, recorded, and the test
 * decides the answer. Installed as `fetch` before any module creates the API client. It stands
 * where the interface's proxy sends `/api/` (web/vite.config.ts): it sees the API's own paths,
 * and a request outside `/api/` never reaches it.
 */
type Answer = (request: Request) => Response | Promise<Response>;

let answer: Answer = () => json({ detail: "no answer set by the test" }, 500);

/** The requests sent since the test started, in order. */
export const sentRequests: Request[] = [];

/** Answer the next requests with `next`. */
export function answerApi(next: Answer): void {
  answer = next;
}

export function json(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
}

export function resetFakeApi(): void {
  sentRequests.length = 0;
  answer = () => json({ detail: "no answer set by the test" }, 500);
}

globalThis.fetch = async (input: RequestInfo | URL, init?: RequestInit) => {
  const sent = new Request(input, init);
  const url = new URL(sent.url);
  if (!url.pathname.startsWith("/api/")) return json({ detail: `${url.pathname} is not behind /api/` }, 404);
  url.pathname = url.pathname.slice("/api".length);
  const body = sent.method === "GET" || sent.method === "HEAD" ? undefined : await sent.arrayBuffer();
  const request = new Request(url, { method: sent.method, headers: sent.headers, body, credentials: sent.credentials });
  sentRequests.push(request.clone());
  return answer(request);
};
