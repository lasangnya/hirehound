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
export async function proxySse(path: string, signal: AbortSignal): Promise<Response> {
  let upstream: Response;
  try {
    upstream = await apiFetch(path, { headers: { Accept: "text/event-stream" }, signal });
  } catch (error) {
    const message =
      error instanceof ApiConfigError ? error.message : "the Hirehound API isn't reachable";
    return Response.json({ detail: message }, { status: 502 });
  }

  if (!upstream.ok || !upstream.body) {
    // 401 / 404 / 409 (no CV) / 503: the API's JSON error, passed on as it is
    const body = await upstream.text();
    return new Response(body, {
      status: upstream.status,
      headers: { "Content-Type": upstream.headers.get("Content-Type") ?? "application/json" },
    });
  }

  return new Response(upstream.body, {
    headers: {
      "Content-Type": "text/event-stream",
      "Cache-Control": "no-cache, no-transform",
      "X-Accel-Buffering": "no", // proxies like nginx must not buffer the stream
    },
  });
}
