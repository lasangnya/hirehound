import type { NextRequest } from "next/server";

import { ApiConfigError, apiFetch } from "@/lib/server/api";

/**
 * GET /api/matches: passes the API's Server-Sent Events stream through to the
 * browser, adding the API token on the way (the browser never sees it).
 *
 * Reading the query string makes this run at request time; a GET handler that
 * reads nothing from the request could be prerendered once at build time.
 */
export async function GET(request: NextRequest): Promise<Response> {
  const query = new URLSearchParams();
  const top = request.nextUrl.searchParams.get("top");
  const rerank = request.nextUrl.searchParams.get("rerank");
  if (top) query.set("top", top);
  if (rerank) query.set("rerank", rerank);

  let upstream: Response;
  try {
    // request.signal: when the browser leaves, this request to the API is cancelled
    // too, and the API then cancels its pending LLM calls (no money spent for nobody)
    upstream = await apiFetch(`/matches?${query}`, {
      headers: { Accept: "text/event-stream" },
      signal: request.signal,
    });
  } catch (error) {
    const message =
      error instanceof ApiConfigError ? error.message : "the Hirehound API isn't reachable";
    return Response.json({ detail: message }, { status: 502 });
  }

  if (!upstream.ok || !upstream.body) {
    // 401 / 409 (no CV) / 503: the API's JSON error, passed on as it is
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
