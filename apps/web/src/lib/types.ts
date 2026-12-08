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
