/**
 * The /matches event payloads. Mirrors the Pydantic models in
 * apps/api/src/api/routes/matches.py: change both together.
 */

export type ChunkSection =
  | "overview"
  | "responsibilities"
  | "requirements"
  | "nice_to_have"
  | "benefits"
  | "about"
  | "other";

export interface Evidence {
  query: string;
  method: "vector" | "keyword";
  section: ChunkSection;
  content: string;
}

export interface MatchedRequirement {
  requirement: string;
  ad_quote: string;
  cv_quote: string;
}

export interface MissingRequirement {
  requirement: string;
  ad_quote: string;
  importance: "must" | "nice";
}

export interface Verdict {
  score: number;
  summary: string;
  matched: MatchedRequirement[];
  missing: MissingRequirement[];
  dropped: string[];
  model: string;
  cached: boolean;
}

export interface Job {
  rank: number;
  job_id: string;
  title: string;
  company: string;
  location: string;
  url: string;
  language: string | null;
  search_score: number;
  rerank_score: number | null;
  evidence: Evidence[];
  other_locations: string[];
  verdict: Verdict | null;
}

export interface FilteredJob {
  job_id: string;
  title: string;
  company: string;
  reasons: { rule: "german" | "years" | "location"; detail: string; quote: string | null }[];
}

export interface Done {
  jobs: number;
  hidden: number;
  verdicts_computed: number;
  verdicts_failed: number;
  cost_usd: string; // a decimal, sent as a string so no precision is lost
}

export type MatchEvent =
  | { event: "job"; data: Job }
  | { event: "filtered"; data: FilteredJob[] }
  | { event: "verdict"; data: { job_id: string; verdict: Verdict } }
  | { event: "verdict_failed"; data: { job_id: string; error: string } }
  | { event: "done"; data: Done }
  | { event: "error"; data: { message: string } };

/** GET /jobs/{id} and the /jobs/{id}/verdict events. Mirrors
 * apps/api/src/api/routes/jobs.py: change both together. */

export interface Block {
  kind: "heading" | "bullet" | "text";
  start: number; // offsets into JobDetail.text; end is exclusive
  end: number;
}

export interface JobDetail {
  job_id: string;
  title: string;
  company: string;
  location: string;
  url: string;
  source: string;
  language: string | null;
  remote: "remote" | "hybrid" | "on_site" | "unknown";
  posted_at: string | null;
  salary_min: number | null;
  salary_max: number | null;
  salary_currency: string | null;
  text: string; // plain text, never HTML
  blocks: Block[];
}

/** Where one verdict item's ad quote is in JobDetail.text. */
export interface Highlight {
  start: number;
  end: number;
  kind: "matched" | "missing";
  index: number; // position in verdict.matched or verdict.missing
  importance: "must" | "nice" | null;
}

export type JobVerdictEvent =
  | { event: "status"; data: { message: string } }
  | { event: "verdict"; data: { verdict: Verdict; highlights: Highlight[] } }
  | { event: "done"; data: { cost_usd: string } }
  | { event: "error"; data: { message: string } };

/** GET /skill-gaps. Mirrors apps/api/src/api/routes/gaps.py: change both together. */

export interface GapJob {
  job_id: string;
  title: string;
  company: string;
  score: number;
  requirement: string;
  ad_quote: string;
  importance: "must" | "nice";
}

export interface SkillGap {
  skill: string;
  must: number; // jobs where it's a must-have
  nice: number; // jobs where it's only nice to have
  unlocks: number; // jobs where it's the only missing must-have
  jobs: GapJob[];
}

export interface GapReport {
  jobs: number; // verdicts looked at; 0 means "run the matching first"
  gaps: SkillGap[];
  cost_usd: string; // merging skill names seen for the first time; usually "0"
}

/**
 * The apply agent. Mirrors apps/api/src/api/routes/agent.py: change both together.
 */

export type AgentRunStatus = "running" | "awaiting_approval" | "done" | "failed";

export interface AgentStep {
  name: string; // the tool: get_job, tailor_cv, save_application, ...
  arguments: Record<string, unknown>;
  ok: boolean;
  result: string; // shortened by the API
}

export interface Drafts {
  cv: string | null; // Markdown, shown as plain text
  letter: string | null;
}

/** A draft's fact check (apps/api/src/api/agent/fact_check.py). */
export interface CheckedUnit {
  text: string;
  start: number; // offsets into the draft; end is exclusive
  end: number;
  verdict: "no_claim" | "supported" | "unsupported";
  cv_quotes: string[]; // the CV text that backs it, verified to be in the CV
  reason: string; // why it's unsupported
}

export interface FactCheck {
  units: CheckedUnit[];
  model: string | null;
  cost_usd: string;
  error: string | null; // the check failed: the draft is unchecked
}

export type Checks = Partial<Record<"cv" | "letter", FactCheck>>;

export interface AgentRun {
  run_id: string;
  job_id: string;
  status: AgentRunStatus;
  steps: AgentStep[];
  drafts: Drafts;
  checks: Checks;
  pending_tool: string | null;
  message: string | null;
  error: string | null;
  cost_usd: string;
  created_at: string;
}

export type AgentEvent =
  | { event: "run"; data: { run_id: string } }
  | { event: "thinking"; data: { step: number } }
  | { event: "tool_started"; data: { name: string; arguments: Record<string, unknown> } }
  | { event: "tool"; data: AgentStep }
  | { event: "approval"; data: { tool: string; drafts: Drafts; checks: Checks; cost_usd: string } }
  | { event: "done"; data: { message: string; cost_usd: string } }
  | { event: "error"; data: { message: string; cost_usd: string | null } };

/** The tracker. Mirrors apps/api/src/api/routes/applications.py. */
export type ApplicationStatus =
  | "ready"
  | "applied"
  | "interview"
  | "offer"
  | "rejected"
  | "withdrawn";

export interface Application {
  id: string;
  job_id: string;
  title: string;
  company: string;
  location: string;
  url: string;
  score: number | null;
  status: ApplicationStatus;
  applied_on: string | null; // YYYY-MM-DD
  notes: string | null;
  created_at: string;
  updated_at: string;
}

export interface ApplicationDetail extends Application {
  tailored_cv: string; // Markdown
  cover_letter: string;
}

/** A job from a LinkedIn alert email, not clipped yet. Mirrors apps/api/src/api/routes/leads.py. */
export interface Lead {
  job_id: string;
  title: string;
  company: string;
  location: string;
  remote: "remote" | "hybrid" | "on_site" | "unknown";
  url: string;
  received_at: string | null;
  notes: string[];
}
