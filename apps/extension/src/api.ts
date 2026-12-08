/**
 * Talking to the Hirehound API from the extension: settings, saving a clip,
 * and reading the fit verdict stream.
 *
 * The extension calls the API directly with the token (no browser page can
 * read it: it lives in the extension's own storage). Host permission for the
 * API's origin lets these requests through without CORS headers.
 */

export interface Settings {
  apiUrl: string; // e.g. http://localhost:8000
  webUrl: string; // e.g. http://localhost:3000, for "Open in Hirehound"
  token: string;
}

export const DEFAULTS: Settings = {
  apiUrl: "http://localhost:8000",
  webUrl: "http://localhost:3000",
  token: "",
};

/** chrome.storage.local: on this computer only (not synced to your Google account). */
export async function loadSettings(): Promise<Settings> {
  const keys: (keyof Settings)[] = ["apiUrl", "webUrl", "token"];
  const stored = await chrome.storage.local.get<Settings>(keys);
  return { ...DEFAULTS, ...stored };
}

export async function saveSettings(settings: Settings): Promise<void> {
  await chrome.storage.local.set(settings);
}

export function trimUrl(url: string): string {
  return url.trim().replace(/\/+$/, "");
}

export class ApiError extends Error {}

async function call(settings: Settings, path: string, init: RequestInit = {}): Promise<Response> {
  const headers = new Headers(init.headers);
  headers.set("Authorization", `Bearer ${settings.token}`);
  let response: Response;
  try {
    response = await fetch(`${trimUrl(settings.apiUrl)}${path}`, { ...init, headers });
  } catch {
    throw new ApiError(`Can't reach the Hirehound API at ${settings.apiUrl}. Is it running?`);
  }
  if (response.status === 401) throw new ApiError("The API token is wrong: check the settings.");
  if (!response.ok) {
    const body = (await response.json().catch(() => null)) as { detail?: unknown } | null;
    const detail = typeof body?.detail === "string" ? body.detail : `request failed (${response.status})`;
    throw new ApiError(detail);
  }
  return response;
}

/** Settings check: the API answers and accepts the token (an unknown job is a 404, not a 401). */
export async function checkConnection(settings: Settings): Promise<void> {
  try {
    await call(settings, "/jobs/00000000-0000-0000-0000-000000000000");
  } catch (error) {
    if (error instanceof ApiError && error.message.includes("no job")) return;
    throw error;
  }
}

export interface ClipIn {
  url: string;
  title: string;
  company: string;
  location: string;
  text: string;
}

export interface ClipOut {
  job_id: string;
  created: boolean;
  indexed: boolean;
}

export async function clipJob(settings: Settings, clip: ClipIn): Promise<ClipOut> {
  const response = await call(settings, "/clip", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(clip),
  });
  return (await response.json()) as ClipOut;
}

export interface Verdict {
  score: number;
  summary: string;
  matched: { requirement: string }[];
  missing: { requirement: string; importance: "must" | "nice" }[];
  cached: boolean;
}

export type VerdictEvent =
  | { event: "status"; data: { message: string } }
  | { event: "verdict"; data: { verdict: Verdict } }
  | { event: "done"; data: { cost_usd: string } }
  | { event: "error"; data: { message: string } };

const EVENTS = new Set(["status", "verdict", "done", "error"]);

/** The fit verdict for one job, event by event (GET /jobs/{id}/verdict). */
export async function* streamVerdict(
  settings: Settings,
  jobId: string,
  signal?: AbortSignal,
): AsyncGenerator<VerdictEvent> {
  const response = await call(settings, `/jobs/${jobId}/verdict`, {
    headers: { Accept: "text/event-stream" },
    signal,
  });
  if (!response.body) return;
  const reader = response.body.pipeThrough(new TextDecoderStream()).getReader();
  const parser = new SseParser();
  for (;;) {
    const { value, done } = await reader.read();
    if (done) return;
    for (const message of parser.push(value)) {
      if (EVENTS.has(message.event)) {
        yield { event: message.event, data: JSON.parse(message.data) } as VerdictEvent;
      }
    }
  }
}

/**
 * Server-Sent Events from text chunks. The same rules as the web app's parser
 * (apps/web/src/lib/sse.ts); the extension is its own package, so it has its
 * own copy of these few lines.
 */
export class SseParser {
  private buffer = "";

  push(chunk: string): { event: string; data: string }[] {
    this.buffer += chunk.replace(/\r\n?/g, "\n");
    const messages: { event: string; data: string }[] = [];
    let end: number;
    while ((end = this.buffer.indexOf("\n\n")) !== -1) {
      const block = this.buffer.slice(0, end);
      this.buffer = this.buffer.slice(end + 2);
      let event = "message";
      const data: string[] = [];
      for (const line of block.split("\n")) {
        if (line.startsWith(":")) continue; // a comment (keep-alive ping)
        const colon = line.indexOf(":");
        const field = colon === -1 ? line : line.slice(0, colon);
        const value = colon === -1 ? "" : line.slice(colon + 1).replace(/^ /, "");
        if (field === "event") event = value;
        else if (field === "data") data.push(value);
      }
      if (data.length) messages.push({ event, data: data.join("\n") });
    }
    return messages;
  }
}
