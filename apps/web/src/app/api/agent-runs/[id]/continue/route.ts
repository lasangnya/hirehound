import type { NextRequest } from "next/server";

import { isJobId } from "@/lib/job-id";
import { proxySse } from "@/lib/server/proxy";

interface ContinueBody {
  decision: { approved: boolean; reason: string } | null;
}

/** Only the fields the API expects go through, with the types it expects. */
function parseBody(value: unknown): ContinueBody | null {
  if (typeof value !== "object" || value === null) return null;
  const decision = (value as { decision?: unknown }).decision;
  if (decision === undefined || decision === null) return { decision: null };
  if (typeof decision !== "object") return null;
  const { approved, reason } = decision as { approved?: unknown; reason?: unknown };
  if (typeof approved !== "boolean") return null;
  if (reason !== undefined && typeof reason !== "string") return null;
  return { decision: { approved, reason: reason ?? "" } };
}

/**
 * POST /api/agent-runs/{id}/continue: approve or reject the drafts, or continue
 * a run that stopped (SSE, passed through).
 */
export async function POST(
  request: NextRequest,
  ctx: RouteContext<"/api/agent-runs/[id]/continue">,
): Promise<Response> {
  const { id } = await ctx.params;
  // Run ids are UUIDs too: the same check keeps path tricks away from the API
  if (!isJobId(id)) return Response.json({ detail: "no agent run with this id" }, { status: 404 });
  const body = parseBody(await request.json().catch(() => null));
  if (!body) return Response.json({ detail: "invalid body" }, { status: 422 });
  return proxySse(`/agent-runs/${id}/continue`, request.signal, { method: "POST", body });
}
