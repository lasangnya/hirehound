import type { NextRequest } from "next/server";

import { isJobId } from "@/lib/job-id";
import { proxySse } from "@/lib/server/proxy";

/** GET /api/jobs/{id}/verdict: the API's verdict stream for one job, passed through. */
export async function GET(
  request: NextRequest,
  ctx: RouteContext<"/api/jobs/[id]/verdict">,
): Promise<Response> {
  const { id } = await ctx.params;
  if (!isJobId(id)) return Response.json({ detail: "no job with this id" }, { status: 404 });
  return proxySse(`/jobs/${id}/verdict`, request.signal);
}
