import type { NextRequest } from "next/server";

import { isJobId } from "@/lib/job-id";
import { proxySse } from "@/lib/server/proxy";

/** POST /api/jobs/{id}/agent-runs: start the apply agent for a job (SSE, passed through). */
export async function POST(
  request: NextRequest,
  ctx: RouteContext<"/api/jobs/[id]/agent-runs">,
): Promise<Response> {
  const { id } = await ctx.params;
  if (!isJobId(id)) return Response.json({ detail: "no job with this id" }, { status: 404 });
  return proxySse(`/jobs/${id}/agent-runs`, request.signal, { method: "POST" });
}
