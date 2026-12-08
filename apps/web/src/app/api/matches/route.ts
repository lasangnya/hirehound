import type { NextRequest } from "next/server";

import { proxySse } from "@/lib/server/proxy";

/**
 * GET /api/matches: the API's /matches stream, passed through (see proxySse).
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
  return proxySse(`/matches?${query}`, request.signal);
}
