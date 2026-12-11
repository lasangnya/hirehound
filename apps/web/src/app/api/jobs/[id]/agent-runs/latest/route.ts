import type { NextRequest } from "next/server";

import { isJobId } from "@/lib/job-id";
import { proxyJson } from "@/lib/server/proxy";

/** GET /api/jobs/{id}/agent-runs/latest: the job's newest agent run (404 if none). */
export async function GET(
  _request: NextRequest,
  ctx: RouteContext<"/api/jobs/[id]/agent-runs/latest">,
): Promise<Response> {
  const { id } = await ctx.params;
  if (!isJobId(id)) return Response.json({ detail: "no job with this id" }, { status: 404 });
  return proxyJson(`/jobs/${id}/agent-runs/latest`);
}
