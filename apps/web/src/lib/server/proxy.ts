import "server-only";

import { ApiConfigError, apiFetch } from "@/lib/server/api";

/**
 * Passes an API Server-Sent Events stream through to the browser, adding the
 * API token on the way (the browser never sees it).
 *
 * `signal`: the browser request's abort signal. When the browser leaves, the
 * request to the API is cancelled too, and the API then cancels its pending
 * LLM calls (no money spent for nobody).
 */
export async function proxySse(
  path: string,
  signal: AbortSignal,
  options: { method?: "GET" | "POST"; body?: unknown } = {},
): Promise<Response> {
  const headers: Record<string, string> = { Accept: "text/event-stream" };
  if (options.body !== undefined) headers["Content-Type"] = "application/json";
  const upstream = await callApi(path, {
    method: options.method ?? "GET",
    headers,
    body: options.body === undefined ? undefined : JSON.stringify(options.body),
    signal,
  });
  if (!(upstream instanceof Response)) return upstream.error;
  if (!upstream.ok || !upstream.body) return passOn(upstream);

  return new Response(upstream.body, {
    headers: {
      "Content-Type": "text/event-stream",
      "Cache-Control": "no-cache, no-transform",
      "X-Accel-Buffering": "no", // proxies like nginx must not buffer the stream
    },
  });
}

/** A JSON answer from the API, passed on with its status (errors included). */
export async function proxyJson(path: string): Promise<Response> {
  const upstream = await callApi(path, {});
  return upstream instanceof Response ? passOn(upstream) : upstream.error;
}

/** The API's answer, or a 502 explaining why there is none. */
async function callApi(path: string, init: RequestInit): Promise<Response | { error: Response }> {
  try {
    return await apiFetch(path, init);
  } catch (error) {
    const message =
      error instanceof ApiConfigError ? error.message : "the Hirehound API isn't reachable";
    return { error: Response.json({ detail: message }, { status: 502 }) };
  }
}

/** 401 / 404 / 409 / 503 and JSON bodies: passed on as they are. */
async function passOn(upstream: Response): Promise<Response> {
  return new Response(await upstream.text(), {
    status: upstream.status,
    headers: { "Content-Type": upstream.headers.get("Content-Type") ?? "application/json" },
  });
}
